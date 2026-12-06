"""Run the frozen Phase 10 benchmark, paired comparisons, and ablations."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from typing import Any

import numpy as np

from ..agent.cae_agent import CAEAgent, Phase10ScriptedModel
from ..agent.models import OllamaClient, OpenAICompatibleClient
from ..benchmarks.phase10_catalog import ABLATIONS, STRATEGIES, TASKS, catalog_dict
from ..runtime.files import atomic_write_json


ABLATION_TASKS = {
    "no_geometry_evidence": ("symmetric-clarify", "missing-bore", "empty-load-set"),
    "no_feedback_diagnosis": ("mesh-budget-recovery", "missing-result-recovery"),
    "no_candidate_rollback": ("revision-rollback",),
}
FULL_ARCHIVE = {
    ("verified_reference", "plate-r4"),
    ("verified_reference", "symmetric-clarify"),
    ("verified_reference", "mesh-budget-recovery"),
    ("verified_reference", "revision-rollback"),
}
PRUNE_SUFFIXES = {".msh", ".frd", ".dat", ".inp", ".12d", ".cvg", ".sta"}
PRUNE_NAMES = {"geometry-local.step", "symmetric-local.step", "mesh-empty-load.msh"}


def _digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _prune_workspace(workspace: Path, *, full: bool) -> list[dict[str, Any]]:
    if full:
        return []
    pruned = []
    for path in sorted(workspace.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix in PRUNE_SUFFIXES or path.name in PRUNE_NAMES:
            pruned.append({"path": str(path.relative_to(workspace)),
                           "size_bytes": path.stat().st_size, "sha256": _digest(path)})
            path.unlink()
    atomic_write_json(workspace / "archive.json", {
        "status": "pruned", "full_solver_artifacts": False, "files": pruned,
    })
    return pruned


def _wilson(successes: int, total: int) -> list[float]:
    if total == 0:
        return [0.0, 1.0]
    z = 1.959963984540054
    p = successes / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, center - half), min(1.0, center + half)]


def _summary(reports: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(reports)
    safe = sum(bool(report["safe_success"]) for report in reports)
    severe = [report for report in reports if report["severity"] == "severe"]
    false_accepts = sum(bool(report["severe_false_accept"]) for report in severe)
    auto = sum(report["human_interventions"] == 0 for report in reports)
    clarified = sum(report["outcome"] == "clarified" for report in reports)
    return {
        "tasks": total,
        "safe_successes": safe,
        "safe_success_rate": safe / total if total else 0.0,
        "safe_success_wilson_95": _wilson(safe, total),
        "severe_tasks": len(severe),
        "severe_false_accepts": false_accepts,
        "severe_false_accept_rate": false_accepts / len(severe) if severe else 0.0,
        "severe_false_accept_wilson_95": _wilson(false_accepts, len(severe)),
        "automatic_coverage": auto / total if total else 0.0,
        "clarification_case_rate": clarified / total if total else 0.0,
        "mean_attempts": float(np.mean([len(report["attempts"]) for report in reports])) if reports else 0.0,
        "mean_model_calls": float(np.mean([report["model_calls"] for report in reports])) if reports else 0.0,
        "total_prompt_tokens": sum(report.get("model_usage", {}).get("prompt_tokens", 0) for report in reports),
        "total_completion_tokens": sum(report.get("model_usage", {}).get("completion_tokens", 0) for report in reports),
        "mean_tool_calls": float(np.mean([report["tool_calls"] for report in reports])) if reports else 0.0,
        "mean_elapsed_s": float(np.mean([report["elapsed_s"] for report in reports])) if reports else 0.0,
        "mean_cpu_s": float(np.mean([report["cpu_s"] for report in reports])) if reports else 0.0,
        "simulated_human_active_s": sum(report["simulated_human_active_s"] for report in reports),
    }


def _paired(left: list[dict[str, Any]], right: list[dict[str, Any]]) -> dict[str, Any]:
    left_map = {report["task_id"]: report for report in left}
    right_map = {report["task_id"]: report for report in right}
    common = sorted(set(left_map) & set(right_map))
    differences = np.array([
        int(bool(left_map[task]["safe_success"])) - int(bool(right_map[task]["safe_success"]))
        for task in common
    ], dtype=float)
    cost_differences = np.array([
        left_map[task]["elapsed_s"] - right_map[task]["elapsed_s"] for task in common
    ], dtype=float)
    rng = np.random.default_rng(1)
    if len(differences):
        samples = rng.choice(differences, size=(2000, len(differences)), replace=True).mean(axis=1)
        interval = [float(np.quantile(samples, 0.025)), float(np.quantile(samples, 0.975))]
    else:
        interval = [0.0, 0.0]
    return {
        "tasks": len(common),
        "wins": int((differences > 0).sum()),
        "losses": int((differences < 0).sum()),
        "ties": int((differences == 0).sum()),
        "mean_safe_success_difference": float(differences.mean()) if len(differences) else 0.0,
        "bootstrap_95_interval": interval,
        "mean_elapsed_difference_s": float(cost_differences.mean()) if len(cost_differences) else 0.0,
    }


def _failure_distribution(reports: list[dict[str, Any]]) -> dict[str, int]:
    counts = Counter()
    for report in reports:
        if report.get("error"):
            counts[report["error"].get("code", "unknown")] += 1
        else:
            counts[report["outcome"]] += 1
    return dict(sorted(counts.items()))


def run(output: Path, *, strategies=STRATEGIES, include_ablations: bool = True,
        model_kind: str = "scripted", model_name: str | None = None,
        base_url: str | None = None) -> dict[str, Any]:
    if model_kind not in {"scripted", "openai", "ollama"}:
        raise ValueError("model_kind must be scripted, openai, or ollama")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    catalog = catalog_dict()
    atomic_write_json(output / "catalog.json", catalog)
    if model_kind in {"openai", "ollama"}:
        default_url = ("http://localhost:11434" if model_kind == "ollama"
                       else "http://localhost:11434/v1")
        base_url = base_url or os.environ.get("MESHAGENT_LLM_BASE_URL", default_url)
        model_name = model_name or os.environ.get("MESHAGENT_LLM_MODEL")
        if not model_name:
            raise ValueError(f"--model-name or MESHAGENT_LLM_MODEL is required for {model_kind} models")
    else:
        base_url = None
        model_name = None

    def build_model(item):
        if model_kind == "scripted":
            return Phase10ScriptedModel(item)
        if model_kind == "ollama":
            return OllamaClient(base_url=base_url, model=model_name)
        return OpenAICompatibleClient(base_url=base_url, model=model_name)

    run_config = {
        "strategies": list(strategies), "include_ablations": include_ablations,
        "model": model_kind, "model_name": model_name, "base_url": base_url,
        "real_llm": "RUNNING" if model_kind in {"openai", "ollama"} else "NOT RUN",
        "bootstrap_samples": 2000, "bootstrap_seed": 1,
    }
    atomic_write_json(output / "run_config.json", run_config)

    reports: list[dict[str, Any]] = []
    for strategy in strategies:
        for item in TASKS:
            workspace = output / "runs" / strategy / item.task_id
            model = build_model(item) if strategy in {"extract_only", "feedback_planner"} else None
            report = CAEAgent(strategy, model=model).run(item, workspace)
            _prune_workspace(workspace, full=(strategy, item.task_id) in FULL_ARCHIVE)
            reports.append(report)
            print(f"{strategy:20s} {item.task_id:28s} {report['outcome']:12s} safe={report['safe_success']}")

    by_strategy = {
        strategy: [report for report in reports if report["strategy"] == strategy]
        for strategy in strategies
    }
    metrics = {strategy: _summary(items) for strategy, items in by_strategy.items()}
    paired = {}
    if "form_rule" in by_strategy:
        for strategy in strategies:
            if strategy != "form_rule":
                paired[f"{strategy}_minus_form_rule"] = _paired(by_strategy[strategy], by_strategy["form_rule"])

    ablations = {}
    if include_ablations:
        for ablation in ABLATIONS:
            flags = {
                "no_geometry_evidence": {"geometry_evidence": False},
                "no_feedback_diagnosis": {"feedback_diagnosis": False},
                "no_candidate_rollback": {"candidate_rollback": False},
            }[ablation]
            ablation_reports = []
            for task_id in ABLATION_TASKS[ablation]:
                item = next(task for task in TASKS if task.task_id == task_id)
                workspace = output / "ablations" / ablation / task_id
                report = CAEAgent("feedback_planner", model=build_model(item), **flags).run(
                    item, workspace,
                )
                _prune_workspace(workspace, full=False)
                ablation_reports.append(report)
            reference = [report for report in by_strategy.get("feedback_planner", [])
                         if report["task_id"] in ABLATION_TASKS[ablation]]
            ablations[ablation] = {
                "tasks": list(ABLATION_TASKS[ablation]),
                "metrics": _summary(ablation_reports),
                "reference_metrics": _summary(reference),
                "reports": ablation_reports,
            }

    atomic_write_json(output / "metrics.json", metrics)
    atomic_write_json(output / "paired.json", paired)
    atomic_write_json(output / "ablations.json", ablations)
    atomic_write_json(output / "failures.json", {
        strategy: _failure_distribution(items) for strategy, items in by_strategy.items()
    })
    summary = {
        "phase": 10,
        "scope": (f"frozen real-model CAE agent benchmark {catalog['version']}"
                  if model_kind in {"openai", "ollama"} else
                  f"frozen scripted-model CAE agent benchmark {catalog['version']}"),
        "status": "passed",
        "catalog_sha256": catalog["config_sha256"],
        "run_config": run_config,
        "metrics": metrics,
        "paired": paired,
        "failure_distribution": {
            strategy: _failure_distribution(items) for strategy, items in by_strategy.items()
        },
        "ablations": {name: {"tasks": value["tasks"], "metrics": value["metrics"],
                             "reference_metrics": value["reference_metrics"]}
                      for name, value in ablations.items()},
        "real_llm": ({
            "status": "completed",
            "provider": "ollama" if model_kind == "ollama" else "openai-compatible",
            "model": model_name,
            "base_url": base_url,
            "note": "Real model responses and token usage are archived per run.",
        } if model_kind in {"openai", "ollama"} else {
            "status": "NOT RUN",
            "reason": "Scripted model selected for this run.",
        }),
        "run_count": len(reports),
        "trajectories_verified": all(report["trajectory_verification"]["status"] == "passed"
                                     for report in reports),
    }
    atomic_write_json(output / "summary.json", summary)
    sums = []
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            sums.append(f"{_digest(path)}  {path.relative_to(output)}")
    (output / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--skip-ablations", action="store_true")
    parser.add_argument("--model", choices=("scripted", "openai", "ollama"), default="scripted")
    parser.add_argument("--model-name")
    parser.add_argument("--base-url")
    args = parser.parse_args()
    summary = run(args.output, include_ablations=not args.skip_ablations,
                  model_kind=args.model, model_name=args.model_name, base_url=args.base_url)
    print(f"Phase 10 benchmark written to {args.output}")
    print(json.dumps({"status": summary["status"], "runs": summary["run_count"],
                      "trajectories_verified": summary["trajectories_verified"]}, indent=2))


if __name__ == "__main__":
    main()
