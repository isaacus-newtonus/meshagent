"""Real LLM-only baseline (local Ollama) vs the scripted baseline on Phase 4 tasks.

Closes the long-standing Phase 4/5 item "real LLM-only NOT RUN": the same
MeshAgent loop and budget as ScriptedLLMBaseline, with the planner/diagnoser
model replaced by a local Ollama chat model (default qwen3:4b). Failures
(model errors, timeouts) are recorded per task, never hidden.
"""

import argparse
import json
from pathlib import Path
import platform
import time

from ..agent.controller import AgentBudget, MeshAgent
from ..agent.models import OllamaClient
from ..runtime.files import atomic_write_json
from .baselines import BenchmarkScriptedModel, _aggregate
from .baselines import CandidateRun
from .catalog import BENCHMARK_TASKS

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = "qwen3:4b"


def _run_agent(task, workspace, model):
    budget = AgentBudget(max_generations=3, max_tool_calls=40, max_time_s=180)
    agent = MeshAgent(model=model, budget=budget)
    return agent.run(task.to_task(), workspace)


def _candidates_from_report(workspace, task):
    report = json.loads((Path(workspace) / "report.json").read_text(encoding="utf-8"))
    candidates = []
    constraints = task.to_task().constraints.to_dict()
    for index, attempt in enumerate(report.get("attempts", []), start=1):
        evaluation = attempt.get("evaluation", {})
        metrics = evaluation.get("metrics") or evaluation.get("data", {}).get("report", {}).get("metrics", {})
        failures = evaluation.get("data", {}).get("report", {}).get("failures", [])
        if attempt.get("generation", {}).get("status") == "failed":
            failures = [attempt["generation"].get("error", {}).get("message", "Generation failed")]
        candidates.append(CandidateRun(index, evaluation.get("status", "failed"), constraints,
                                       metrics, failures, 1, 0, 0.0, str(workspace),
                                       str(workspace / "report.json")))
        if attempt.get("adjustment"):
            constraints = attempt["adjustment"]["constraints"]
    return candidates, report


def run(output, model_name=DEFAULT_MODEL, timeout_s=180):
    output = Path(output)
    require_not_exists = not output.exists()
    if not require_not_exists:
        raise ValueError(f"Output directory must not exist: {output}")
    output.mkdir(parents=True)
    report = {
        "status": "failed",
        "work_package": "Phase 4 real LLM-only baseline (closure)",
        "environment": {"platform": platform.platform(), "model": model_name},
        "tasks": [],
    }
    started_all = time.perf_counter()
    try:
        for task in BENCHMARK_TASKS:
            for label, make_model in (
                ("scripted", lambda: BenchmarkScriptedModel()),
                ("llm_only", lambda: OllamaClient(model=model_name, timeout_s=timeout_s)),
            ):
                workspace = output / label / task.task_id
                workspace.mkdir(parents=True)
                model = make_model()
                entry = {"task_id": task.task_id, "strategy": label, "status": "failed"}
                started = time.perf_counter()
                try:
                    _run_agent(task, workspace, model)
                    candidates, agent_report = _candidates_from_report(workspace, task)
                    elapsed = time.perf_counter() - started
                    if candidates:
                        aggregate = _aggregate(label, task, candidates, elapsed, getattr(model, "calls", 0))
                        best = aggregate.best_candidate or {}
                        entry.update({
                            "status": aggregate.status,
                            "generations": aggregate.generations,
                            "tool_calls": agent_report.get("tool_calls", aggregate.tool_calls),
                            "elapsed_s": elapsed,
                            "model_calls": getattr(model, "calls", 0),
                            "prompt_tokens": getattr(model, "prompt_tokens", 0),
                            "completion_tokens": getattr(model, "completion_tokens", 0),
                            "best_metrics": best.get("metrics", {}),
                            "failure_type": aggregate.failure_type,
                        })
                    else:
                        entry["error"] = "agent produced no attempts"
                except Exception as error:
                    entry["error"] = f"{type(error).__name__}: {error}"
                    entry["elapsed_s"] = float(time.perf_counter() - started)
                    entry["model_calls"] = getattr(model, "calls", 0)
                report["tasks"].append(entry)
                print(f"{label} {task.task_id}: {entry['status']} ({entry.get('elapsed_s', 0):.1f}s)", flush=True)
        def successes(label):
            return sum(1 for t in report["tasks"] if t["strategy"] == label and t["status"] == "passed")
        report["summary"] = {
            "tasks": len(BENCHMARK_TASKS),
            "scripted_successes": successes("scripted"),
            "llm_only_successes": successes("llm_only"),
            "wall_time_s": float(time.perf_counter() - started_all),
        }
        report["status"] = "passed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        atomic_write_json(output / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    try:
        report = run(args.output, model_name=args.model)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(report["summary"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
