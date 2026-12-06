"""Run Phase 10B protocol attribution, generalization blind test, and stability."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
from typing import Any

import numpy as np

from ..agent.cae_agent import CAEAgent, Phase10ScriptedModel
from ..agent.models import OllamaClient, OpenAICompatibleClient
from ..benchmarks.phase10b_catalog import (
    ATTRIBUTION_CONFIGS, GENERALIZATION_CONFIGS, GENERALIZATION_TASKS,
    PROTOCOLS, catalog_dict,
)
from ..benchmarks.phase10_catalog import TASKS as ATTRIBUTION_TASKS
from ..benchmarks.phase10_runner import _failure_distribution, _paired, _prune_workspace, _summary
from ..runtime.files import atomic_write_json


CONFIG_SPECS = {
    "rule": ("form_rule", "flat"),
    "nested_extract": ("extract_only", "nested"),
    "flat_raw_extract": ("extract_only", "flat_raw"),
    "flat_extract": ("extract_only", "flat"),
    "flat_feedback": ("feedback_planner", "flat"),
    "verified_reference": ("verified_reference", "flat"),
}
STABILITY_TASKS = (
    "plate-r4", "external-plate-r6", "symmetric-clarify", "missing-bore",
    "mesh-budget-recovery", "revision-rollback",
)
STABILITY_CONFIGS = ("flat_extract", "flat_feedback")
STABILITY_REPEATS = 3


def _digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _stability_summary(reports: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for report in reports:
        grouped.setdefault((report["config"], report["task_id"]), []).append(report)
    result = {}
    for (config, task_id), items in sorted(grouped.items()):
        success = np.array([int(bool(item["safe_success"])) for item in items], dtype=float)
        elapsed = np.array([item["elapsed_s"] for item in items], dtype=float)
        calls = np.array([item["model_calls"] for item in items], dtype=float)
        result[f"{config}/{task_id}"] = {
            "repeats": len(items),
            "success_mean": float(success.mean()),
            "success_std": float(success.std()),
            "success_min": float(success.min()),
            "success_max": float(success.max()),
            "elapsed_mean_s": float(elapsed.mean()),
            "elapsed_std_s": float(elapsed.std()),
            "elapsed_min_s": float(elapsed.min()),
            "elapsed_max_s": float(elapsed.max()),
            "model_calls_mean": float(calls.mean()),
            "model_calls_std": float(calls.std()),
        }
    return result


def run(output: Path, *, model_kind: str = "scripted", model_name: str | None = None,
        base_url: str | None = None, include_stability: bool = True,
        resume: bool = False) -> dict[str, Any]:
    if model_kind not in {"scripted", "openai", "ollama"}:
        raise ValueError("model_kind must be scripted, openai, or ollama")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=resume)
    catalog = catalog_dict()
    if resume:
        existing_catalog = json.loads((output / "catalog.json").read_text())
        if existing_catalog.get("config_sha256") != catalog["config_sha256"]:
            raise ValueError("Resume catalog hash does not match the frozen catalog")
    else:
        atomic_write_json(output / "catalog.json", catalog)

    if model_kind in {"openai", "ollama"}:
        default_url = "http://localhost:11434" if model_kind == "ollama" else "http://localhost:11434/v1"
        base_url = base_url or os.environ.get("MESHAGENT_LLM_BASE_URL", default_url)
        model_name = model_name or os.environ.get("MESHAGENT_LLM_MODEL")
        if not model_name:
            raise ValueError(f"--model-name or MESHAGENT_LLM_MODEL is required for {model_kind}")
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
        "model": model_kind, "model_name": model_name, "base_url": base_url,
        "protocols": list(PROTOCOLS), "include_stability": include_stability,
        "stability_repeats": STABILITY_REPEATS if include_stability else 0,
        "bootstrap_samples": 2000, "bootstrap_seed": 1,
    }
    if resume:
        existing_config = json.loads((output / "run_config.json").read_text())
        for key in ("model", "model_name", "base_url", "include_stability"):
            if existing_config.get(key) != run_config.get(key):
                raise ValueError(f"Resume run config mismatch for {key}")
    else:
        atomic_write_json(output / "run_config.json", run_config)

    def run_one(group: str, config: str, item, workspace: Path, repeat: int | None = None):
        report_path = workspace / "report.json"
        if resume and report_path.is_file():
            report = json.loads(report_path.read_text())
            report.update({"group": group, "config": config, "protocol": CONFIG_SPECS[config][1],
                           "repeat": repeat})
            return report
        strategy, protocol = CONFIG_SPECS[config]
        model = build_model(item) if strategy in {"extract_only", "feedback_planner"} else None
        report = CAEAgent(strategy, model=model, extraction_protocol=protocol).run(item, workspace)
        report.update({"group": group, "config": config, "protocol": protocol,
                       "repeat": repeat})
        atomic_write_json(workspace / "report.json", report)
        _prune_workspace(workspace, full=False)
        return report

    attribution = []
    for config in ATTRIBUTION_CONFIGS:
        for item in ATTRIBUTION_TASKS:
            workspace = output / "attribution" / config / item.task_id
            report = run_one("attribution", config, item, workspace)
            attribution.append(report)
            print(f"attribution {config:20s} {item.task_id:28s} {report['outcome']:12s}")

    generalization = []
    for config in GENERALIZATION_CONFIGS:
        for item in GENERALIZATION_TASKS:
            workspace = output / "generalization" / config / item.task_id
            report = run_one("generalization", config, item, workspace)
            generalization.append(report)
            print(f"generalization {config:20s} {item.task_id:28s} {report['outcome']:12s}")

    stability = []
    if include_stability:
        for config in STABILITY_CONFIGS:
            for repeat in range(1, STABILITY_REPEATS + 1):
                for task_id in STABILITY_TASKS:
                    item = next(task for task in ATTRIBUTION_TASKS if task.task_id == task_id)
                    workspace = output / "stability" / config / f"repeat-{repeat}" / task_id
                    report = run_one("stability", config, item, workspace, repeat)
                    stability.append(report)
                    print(f"stability {config:20s} repeat={repeat} {task_id:28s} {report['outcome']:12s}")

    def by_config(reports):
        return {config: [report for report in reports if report["config"] == config]
                for config in dict.fromkeys(report["config"] for report in reports)}

    attribution_by_config = by_config(attribution)
    generalization_by_config = by_config(generalization)
    attribution_metrics = {config: _summary(items)
                           for config, items in attribution_by_config.items()}
    generalization_metrics = {config: _summary(items)
                              for config, items in generalization_by_config.items()}

    def compare(reports_by_config, left, right):
        if left not in reports_by_config or right not in reports_by_config:
            return None
        return _paired(reports_by_config[left], reports_by_config[right])

    attribution_paired = {
        "flat_extract_minus_flat_raw_extract": compare(
            attribution_by_config, "flat_extract", "flat_raw_extract"),
        "flat_extract_minus_nested_extract": compare(
            attribution_by_config, "flat_extract", "nested_extract"),
        "flat_feedback_minus_flat_extract": compare(
            attribution_by_config, "flat_feedback", "flat_extract"),
        "flat_feedback_minus_rule": compare(
            attribution_by_config, "flat_feedback", "rule"),
    }
    generalization_paired = {
        "flat_extract_minus_rule": compare(
            generalization_by_config, "flat_extract", "rule"),
        "flat_feedback_minus_rule": compare(
            generalization_by_config, "flat_feedback", "rule"),
        "flat_feedback_minus_flat_extract": compare(
            generalization_by_config, "flat_feedback", "flat_extract"),
    }

    atomic_write_json(output / "attribution_metrics.json", attribution_metrics)
    atomic_write_json(output / "generalization_metrics.json", generalization_metrics)
    atomic_write_json(output / "attribution_paired.json", attribution_paired)
    atomic_write_json(output / "generalization_paired.json", generalization_paired)
    atomic_write_json(output / "stability.json", _stability_summary(stability))
    atomic_write_json(output / "failures.json", {
        "attribution": {config: _failure_distribution(items)
                        for config, items in attribution_by_config.items()},
        "generalization": {config: _failure_distribution(items)
                           for config, items in generalization_by_config.items()},
    })

    all_reports = attribution + generalization + stability
    summary = {
        "phase": "10B",
        "scope": "protocol attribution and generalization blind test",
        "status": "completed",
        "catalog_sha256": catalog["config_sha256"],
        "run_config": run_config,
        "attribution": {
            "metrics": attribution_metrics,
            "paired": attribution_paired,
            "failures": {config: _failure_distribution(items)
                         for config, items in attribution_by_config.items()},
        },
        "generalization": {
            "metrics": generalization_metrics,
            "paired": generalization_paired,
            "failures": {config: _failure_distribution(items)
                         for config, items in generalization_by_config.items()},
        },
        "stability": _stability_summary(stability),
        "real_llm": ({
            "status": "completed",
            "provider": "ollama" if model_kind == "ollama" else "openai-compatible",
            "model": model_name,
            "base_url": base_url,
        } if model_kind in {"openai", "ollama"} else {
            "status": "NOT RUN", "reason": "Scripted model selected for this run.",
        }),
        "run_count": len(all_reports),
        "trajectories_verified": all(report["trajectory_verification"]["status"] == "passed"
                                     for report in all_reports),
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
    parser.add_argument("--model", choices=("scripted", "openai", "ollama"), default="scripted")
    parser.add_argument("--model-name")
    parser.add_argument("--base-url")
    parser.add_argument("--skip-stability", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    summary = run(args.output, model_kind=args.model, model_name=args.model_name,
                  base_url=args.base_url, include_stability=not args.skip_stability,
                  resume=args.resume)
    print(f"Phase 10B benchmark written to {args.output}")
    print(json.dumps({"status": summary["status"], "runs": summary["run_count"],
                      "trajectories_verified": summary["trajectories_verified"]}, indent=2))


if __name__ == "__main__":
    main()
