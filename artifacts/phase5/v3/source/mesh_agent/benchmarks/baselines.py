"""Phase 4 non-RL baselines operating under a common generation budget."""

from dataclasses import dataclass, field, replace
from hashlib import sha256
import json
from pathlib import Path
import random
import time
from typing import Any

import numpy as np

from ..agent.controller import AgentBudget, MeshAgent
from ..agent.models import ModelClient
from ..runtime import TrajectoryStore
from ..schemas import MeshConstraints
from ..skills.meshing import GenerateValidatedMeshSkill
from .bayesian import acquisition_candidate
from .catalog import BenchmarkTask


@dataclass
class CandidateRun:
    index: int
    status: str
    constraints: dict[str, Any]
    metrics: dict[str, Any]
    failures: list[str]
    generations: int
    tool_calls: int
    elapsed_s: float
    workspace: str
    report_path: str

    def to_dict(self):
        return {"index": self.index, "status": self.status, "constraints": self.constraints,
                "metrics": self.metrics, "failures": self.failures, "generations": self.generations,
                "tool_calls": self.tool_calls, "elapsed_s": self.elapsed_s,
                "workspace": self.workspace, "report_path": self.report_path}


@dataclass
class BaselineResult:
    baseline: str
    task_id: str
    status: str
    best_candidate: dict[str, Any] | None
    candidates: list[CandidateRun]
    generations: int
    tool_calls: int
    elapsed_s: float
    cpu_s: float = 0.0
    model_calls: int = 0
    model_cost: float = 0.0
    failure_type: str | None = None
    config_hash: str = ""

    def to_dict(self):
        return {"baseline": self.baseline, "task_id": self.task_id, "status": self.status,
                "best_candidate": self.best_candidate,
                "candidates": [candidate.to_dict() for candidate in self.candidates],
                "generations": self.generations, "tool_calls": self.tool_calls,
                "elapsed_s": self.elapsed_s, "cpu_s": self.cpu_s, "model_calls": self.model_calls,
                "model_cost": self.model_cost, "failure_type": self.failure_type,
                "config_hash": self.config_hash}


class BenchmarkScriptedModel(ModelClient):
    name = "benchmark-scripted"

    def __init__(self):
        self.calls = 0

    def complete(self, prompt: str, response_schema: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        if "strategy" in response_schema.get("properties", {}):
            return {"strategy": "balanced", "rationale": "Use validated defaults and recover from tool feedback."}
        lowered = prompt.lower()
        if "triangle count" in lowered:
            action = "increase_size"
        elif "quality" in lowered:
            action = "decrease_size"
        else:
            action = "stop"
        return {"action": action, "rationale": "Scripted baseline reacts to structured tool feedback."}


def _events(workspace: Path):
    path = workspace / "trajectory.jsonl"
    return TrajectoryStore(path).read() if path.is_file() else []


def _extract_metrics(result, report: dict) -> dict:
    if result.data.get("metrics"):
        return result.data["metrics"]
    for attempt in reversed(report.get("attempts", [])):
        evaluation = attempt.get("evaluation", {})
        if evaluation.get("metrics"):
            return evaluation["metrics"]
        metrics = evaluation.get("data", {}).get("report", {}).get("metrics")
        if metrics:
            return metrics
    return {}


def _run_skill(task: BenchmarkTask, constraints: dict, workspace: Path) -> CandidateRun:
    started = time.monotonic()
    spec = replace(task.to_task(), constraints=MeshConstraints.from_dict(constraints))
    try:
        result = GenerateValidatedMeshSkill(max_attempts=1).run(spec, workspace)
        report = json.loads((workspace / "report.json").read_text(encoding="utf-8"))
        events = _events(workspace)
        failures = [result.error.message] if result.error else []
        return CandidateRun(
            index=0,
            status=result.status,
            constraints=constraints,
            metrics=_extract_metrics(result, report),
            failures=failures,
            generations=sum(event["tool"] == "generate_mesh" for event in events),
            tool_calls=len(events),
            elapsed_s=round(time.monotonic() - started, 6),
            workspace=str(workspace),
            report_path=str(workspace / "report.json"),
        )
    except Exception as error:
        return CandidateRun(0, "failed", constraints, {}, [f"{type(error).__name__}: {error}"], 0, 0,
                            round(time.monotonic() - started, 6), str(workspace), str(workspace / "report.json"))


def _legal(candidate: CandidateRun) -> bool:
    metrics = candidate.metrics
    if metrics.get("degenerate_triangles", 0) or metrics.get("inverted_triangles", 0):
        return False
    geometry_tokens = ("Boundary", "Mesh area", "Euler", "domain", "excluded", "Gap", "corner", "analytic", "polygon")
    return not any(any(token in failure for token in geometry_tokens) for failure in candidate.failures)


def _score(candidate: CandidateRun) -> float:
    if not _legal(candidate):
        return -1e9
    metrics = candidate.metrics
    base = (float(metrics.get("min_shape_quality", 0))
            - float(metrics.get("low_shape_quality_fraction", 1))
            - float(metrics.get("triangles", 0)) * 1e-6)
    return base + (10.0 if candidate.status == "passed" else 0.0)


def _aggregate(baseline: str, task: BenchmarkTask, candidates: list[CandidateRun],
               elapsed_s: float, model_calls: int = 0) -> BaselineResult:
    for index, candidate in enumerate(candidates, start=1):
        candidate.index = index
    best = max(candidates, key=_score)
    passed = [candidate for candidate in candidates if candidate.status == "passed"]
    status = "passed" if passed else "failed"
    config = json.dumps({"baseline": baseline, "task": task.to_dict(),
                         "candidates": [candidate.constraints for candidate in candidates]},
                        sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return BaselineResult(
        baseline=baseline,
        task_id=task.task_id,
        status=status,
        best_candidate=best.to_dict(),
        candidates=candidates,
        generations=sum(candidate.generations for candidate in candidates),
        tool_calls=sum(candidate.tool_calls for candidate in candidates),
        elapsed_s=round(elapsed_s, 6),
        model_calls=model_calls,
        failure_type=None if passed else (best.failures[0] if best.failures else "unknown"),
        config_hash=sha256(config.encode("utf-8")).hexdigest(),
    )


class FixedBaseline:
    name = "fixed"

    def run(self, task: BenchmarkTask, workspace: Path) -> BaselineResult:
        started = time.monotonic()
        candidate = _run_skill(task, task.to_task().constraints.to_dict(), workspace / "candidate-01")
        return _aggregate(self.name, task, [candidate], time.monotonic() - started)


class ExpertBaseline:
    name = "expert"

    def run(self, task: BenchmarkTask, workspace: Path) -> BaselineResult:
        started = time.monotonic()
        model = None
        result = MeshAgent(model=model, budget=AgentBudget(max_generations=3, max_tool_calls=40, max_time_s=120)).run(
            task.to_task(), workspace,
        )
        report = json.loads((workspace / "report.json").read_text(encoding="utf-8"))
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
        aggregate = _aggregate(self.name, task, candidates, time.monotonic() - started)
        aggregate.tool_calls = report.get("tool_calls", aggregate.tool_calls)
        aggregate.generations = report.get("generations", aggregate.generations)
        return aggregate


class RandomSearchBaseline:
    name = "random"

    def __init__(self, seed: int = 1, candidates: int = 3):
        self.seed = seed
        self.candidates = candidates

    def run(self, task: BenchmarkTask, workspace: Path) -> BaselineResult:
        started = time.monotonic()
        rng = random.Random(self.seed)
        default = task.to_task().constraints
        runs = []
        for index in range(self.candidates):
            global_size = rng.uniform(default.global_size_mm * 0.85, default.global_size_mm * 1.35)
            local_size = rng.uniform(default.local_size_mm * 0.75,
                                     min(default.local_size_mm * 1.25, global_size * 0.8))
            constraints = replace(default, global_size_mm=global_size, local_size_mm=local_size).to_dict()
            runs.append(_run_skill(task, constraints, workspace / f"candidate-{index + 1:02d}"))
        return _aggregate(self.name, task, runs, time.monotonic() - started)


class BayesianSearchBaseline:
    name = "bayesian"

    def __init__(self, seed: int = 1, candidates: int = 3):
        self.seed = seed
        self.candidates = candidates

    def run(self, task: BenchmarkTask, workspace: Path) -> BaselineResult:
        started = time.monotonic()
        rng = random.Random(self.seed)
        default = task.to_task().constraints
        lower = np.log([default.global_size_mm * 0.85, default.local_size_mm * 0.75])
        upper = np.log([default.global_size_mm * 1.35, default.local_size_mm * 1.25])
        runs = []
        observed_x = []
        observed_y = []
        for index in range(self.candidates):
            if index < 2 or not observed_x:
                point = np.array([rng.uniform(lower[0], upper[0]), rng.uniform(lower[1], upper[1])])
                if point[1] >= point[0]:
                    point[1] = point[0] - 0.05
            else:
                point = acquisition_candidate(np.array(observed_x), np.array(observed_y), lower, upper)
            global_size, local_size = np.exp(point)
            constraints = replace(default, global_size_mm=float(global_size),
                                  local_size_mm=float(local_size)).to_dict()
            candidate = _run_skill(task, constraints, workspace / f"candidate-{index + 1:02d}")
            runs.append(candidate)
            observed_x.append(point.tolist())
            observed_y.append(_score(candidate))
        return _aggregate(self.name, task, runs, time.monotonic() - started)


class ScriptedLLMBaseline:
    name = "scripted-llm"

    def run(self, task: BenchmarkTask, workspace: Path) -> BaselineResult:
        started = time.monotonic()
        model = BenchmarkScriptedModel()
        MeshAgent(model=model, budget=AgentBudget(max_generations=3, max_tool_calls=40, max_time_s=120)).run(
            task.to_task(), workspace,
        )
        report = json.loads((workspace / "report.json").read_text(encoding="utf-8"))
        candidates = []
        constraints = task.to_task().constraints.to_dict()
        for index, attempt in enumerate(report.get("attempts", []), start=1):
            evaluation = attempt.get("evaluation", {})
            metrics = evaluation.get("metrics") or evaluation.get("data", {}).get("report", {}).get("metrics", {})
            failures = evaluation.get("data", {}).get("report", {}).get("failures", [])
            candidates.append(CandidateRun(index, evaluation.get("status", "failed"), constraints,
                                           metrics, failures, 1, 0, 0.0, str(workspace),
                                           str(workspace / "report.json")))
            if attempt.get("adjustment"):
                constraints = attempt["adjustment"]["constraints"]
        aggregate = _aggregate(self.name, task, candidates, time.monotonic() - started, model.calls)
        aggregate.tool_calls = report.get("tool_calls", aggregate.tool_calls)
        aggregate.generations = report.get("generations", aggregate.generations)
        return aggregate


BASELINES = {
    "fixed": FixedBaseline,
    "expert": ExpertBaseline,
    "random": RandomSearchBaseline,
    "bayesian": BayesianSearchBaseline,
    "scripted-llm": ScriptedLLMBaseline,
}
