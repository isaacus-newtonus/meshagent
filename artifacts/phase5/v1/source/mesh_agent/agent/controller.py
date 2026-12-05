"""Budgeted Planner–Executor–Evaluator–Diagnoser agent controller."""

from dataclasses import dataclass, field, replace
from hashlib import sha256
import json
from pathlib import Path
import time
from typing import Any

from ..errors import BudgetExceededError, ErrorInfo, MeshAgentError
from ..runtime import CandidateRecord, CandidateStore, TaskState, TaskStateMachine, TrajectoryStore
from ..runtime.files import atomic_write_json
from ..schemas import MeshTaskSpec
from ..tools import build_default_registry
from ..tools.base import ToolContext
from .diagnoser import Diagnoser, apply_adjustment
from .models import ModelClient
from .planner import Planner


@dataclass(frozen=True)
class AgentBudget:
    max_tool_calls: int = 40
    max_generations: int = 3
    max_time_s: float = 120.0
    max_triangles: int | None = None

    def __post_init__(self):
        if type(self.max_tool_calls) is not int or self.max_tool_calls <= 0:
            raise ValueError("max_tool_calls must be a positive integer")
        if type(self.max_generations) is not int or self.max_generations <= 0:
            raise ValueError("max_generations must be a positive integer")
        if type(self.max_time_s) not in (int, float) or not 0 < self.max_time_s < float("inf"):
            raise ValueError("max_time_s must be finite and positive")
        if self.max_triangles is not None and (type(self.max_triangles) is not int or self.max_triangles <= 0):
            raise ValueError("max_triangles must be a positive integer or null")

    def to_dict(self):
        return {"max_tool_calls": self.max_tool_calls, "max_generations": self.max_generations,
                "max_time_s": self.max_time_s, "max_triangles": self.max_triangles}


@dataclass
class AgentResult:
    status: str
    data: dict[str, Any]
    error: ErrorInfo | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self):
        return {"status": self.status, "data": self.data,
                "error": self.error.to_dict() if self.error else None,
                "attempts": self.attempts}


class MeshAgent:
    def __init__(self, registry=None, model: ModelClient | None = None,
                 budget: AgentBudget | None = None):
        self.registry = registry or build_default_registry()
        self.model = model
        self.budget = budget or AgentBudget()
        self.planner = Planner(self.registry)
        self.diagnoser = Diagnoser()

    def run(self, task: MeshTaskSpec, workspace: Path) -> AgentResult:
        workspace = workspace.resolve()
        workspace.mkdir(parents=True, exist_ok=True)
        trajectory_path = workspace / "trajectory.jsonl"
        agent_trace_path = workspace / "agent_trace.jsonl"
        if trajectory_path.exists() or agent_trace_path.exists():
            raise ValueError(f"Agent workspace already contains traces: {workspace}")
        if self.budget.max_triangles is not None:
            current = task.constraints.max_triangles
            cap = self.budget.max_triangles if current is None else min(current, self.budget.max_triangles)
            task = replace(task, constraints=replace(task.constraints, max_triangles=cap))

        trajectory = TrajectoryStore(trajectory_path)
        agent_trace = TrajectoryStore(agent_trace_path)
        context = ToolContext(workspace, trajectory.record)
        state = TaskStateMachine(task.task_id)
        store = CandidateStore(workspace)
        started = time.monotonic()
        tool_calls = 0
        generations = 0
        seen_actions: dict[str, int] = {}
        attempts: list[dict[str, Any]] = []
        best_candidate: CandidateRecord | None = None
        best_score = float("-inf")
        report = {"task": task.to_dict(), "budget": self.budget.to_dict(), "status": "failed",
                  "attempts": attempts, "trajectory": trajectory_path.name,
                  "agent_trace": agent_trace_path.name}

        def record(event: str, **payload):
            agent_trace.record({"event": event, **payload})

        def finish(result: AgentResult):
            report.update(status=result.status, state=state.state.value, state_history=state.history,
                          tool_calls=tool_calls, generations=generations,
                          elapsed_s=round(time.monotonic() - started, 6))
            if result.error:
                report["error"] = result.error.to_dict()
            if best_candidate is not None:
                report["best_candidate_id"] = best_candidate.candidate_id
            atomic_write_json(workspace / "report.json", report)
            return result

        def fail(code: str, message: str, details=None):
            if state.state is not TaskState.FAILED:
                state.transition(TaskState.FAILED, message)
            data = {"report": "report.json", "trajectory": trajectory_path.name,
                    "agent_trace": agent_trace_path.name}
            if best_candidate is not None:
                data["best_candidate_id"] = best_candidate.candidate_id
                data["best_candidate"] = str(best_candidate.mesh_path.relative_to(workspace))
            return finish(AgentResult("failed", data, ErrorInfo(code, message, details or {}), attempts))

        def check_time():
            if time.monotonic() - started > self.budget.max_time_s:
                raise BudgetExceededError("Agent time budget exhausted")

        def invoke(name: str, inputs: dict):
            nonlocal tool_calls
            check_time()
            if tool_calls >= self.budget.max_tool_calls:
                raise BudgetExceededError("Agent tool-call budget exhausted")
            key = sha256(json.dumps({"tool": name, "inputs": inputs}, sort_keys=True,
                                    ensure_ascii=True, allow_nan=False).encode("utf-8")).hexdigest()
            if seen_actions.get(key, 0) >= 1:
                raise BudgetExceededError("Repeated tool action detected", {"tool": name})
            seen_actions[key] = seen_actions.get(key, 0) + 1
            result = self.registry.invoke(name, inputs, context)
            tool_calls += 1
            record("tool_call", tool=name, status=result.status,
                   error=result.error.to_dict() if result.error else None)
            return result

        def candidate_score(evaluation_report: dict):
            metrics = evaluation_report.get("metrics", {})
            if metrics.get("degenerate_triangles", 0) or metrics.get("inverted_triangles", 0):
                return None
            task_failures = ("Triangle count", "Minimum shape quality", "Low shape quality fraction")
            if any(not any(token in failure for token in task_failures)
                   for failure in evaluation_report.get("failures", [])):
                return None
            return (float(metrics.get("min_shape_quality", 0))
                    - float(metrics.get("low_shape_quality_fraction", 1))
                    - float(metrics.get("triangles", 0)) * 1e-6)

        try:
            plan = self.planner.plan(task, self.model)
            report["plan"] = plan.to_dict()
            record("plan", strategy=plan.strategy, rationale=plan.rationale)

            analyzed = invoke("analyze_geometry", {"case": task.case})
            if analyzed.status != "passed":
                return fail("geometry_analysis_failed", analyzed.error.message, analyzed.error.details)
            report["geometry"] = analyzed.data["geometry"]
            state.transition(TaskState.GEOMETRY_ANALYZED)

            detected = invoke("detect_features", {"case": task.case})
            if detected.status != "passed":
                return fail("feature_detection_failed", detected.error.message, detected.error.details)
            report["features"] = detected.data["features"]

            constraints = task.constraints.to_dict()
            for tool_name, inputs in (
                ("set_global_size", {"constraints": constraints, "global_size_mm": constraints["global_size_mm"]}),
                ("set_local_size", {"constraints": constraints, "local_size_mm": constraints["local_size_mm"],
                                    "transition_distance_mm": constraints["transition_distance_mm"]}),
                ("set_mesh_algorithm", {"constraints": constraints, "algorithm": constraints["algorithm"]}),
            ):
                configured = invoke(tool_name, inputs)
                if configured.status != "passed":
                    return fail("configuration_failed", configured.error.message, configured.error.details)
                constraints = configured.data["constraints"]
            state.transition(TaskState.CONFIGURED)

            while generations < self.budget.max_generations:
                check_time()
                if generations >= self.budget.max_generations:
                    break
                attempt = {"number": len(attempts) + 1, "algorithm": constraints["algorithm"]}
                attempts.append(attempt)
                generated = invoke("generate_mesh", {
                    "case": task.case, "refine": task.refine, "constraints": constraints,
                    "output_dir": f"work/attempt-{len(attempts)}",
                })
                generations += 1
                attempt["generation"] = generated.to_dict()
                if generated.status != "passed":
                    diagnosis = self.diagnoser.diagnose(attempt, task)
                    attempt["diagnosis"] = diagnosis.to_dict()
                    action, rationale = self.diagnoser.choose_action(diagnosis, task, self.model)
                    record("diagnosis", attempt=attempt["number"], diagnosis=diagnosis.to_dict(),
                           action=action, rationale=rationale)
                    if action == "stop":
                        return fail(diagnosis.code, diagnosis.message, diagnosis.details)
                    constraints = apply_adjustment(constraints, action)
                    attempt["adjustment"] = {"action": action, "constraints": constraints}
                    continue

                state.transition(TaskState.CANDIDATE_GENERATED)
                evaluated = invoke("evaluate_mesh", {
                    "mesh_path": generated.data["candidate"], "case": task.case,
                    "refine": task.refine, "constraints": constraints,
                })
                state.transition(TaskState.EVALUATED)
                attempt["evaluation"] = evaluated.to_dict()
                located = invoke("locate_bad_elements", {
                    "mesh_path": generated.data["candidate"], "case": task.case,
                    "quality_threshold": constraints["min_shape_quality"]
                    if constraints.get("min_shape_quality") is not None else 0.20,
                })
                attempt["bad_elements"] = located.to_dict()
                evaluation_report = evaluated.data.get("report", {"status": "failed", "failures": []})
                candidate = store.create(workspace / generated.data["candidate"], evaluation_report,
                                         extra_metadata={"task": task.to_dict(), "attempt": attempt["number"]})
                attempt["candidate_id"] = candidate.candidate_id
                score = candidate_score(evaluation_report)
                if score is not None and score > best_score:
                    best_candidate, best_score = candidate, score

                if evaluated.status == "passed":
                    store.commit(candidate.candidate_id)
                    state.transition(TaskState.COMMITTED)
                    data = {"report": "report.json", "mesh": "mesh.msh", "candidate_id": candidate.candidate_id,
                            "metrics": evaluated.metrics, "trajectory": trajectory_path.name,
                            "agent_trace": agent_trace_path.name}
                    report.update(mesh="mesh.msh", candidate_id=candidate.candidate_id, metrics=evaluated.metrics)
                    record("committed", candidate_id=candidate.candidate_id)
                    return finish(AgentResult("passed", data, attempts=attempts))

                diagnosis = self.diagnoser.diagnose(attempt, task)
                attempt["diagnosis"] = diagnosis.to_dict()
                action, rationale = self.diagnoser.choose_action(diagnosis, task, self.model)
                record("diagnosis", attempt=attempt["number"], diagnosis=diagnosis.to_dict(),
                       action=action, rationale=rationale)
                if action == "stop":
                    return fail(diagnosis.code, diagnosis.message, diagnosis.details)
                constraints = apply_adjustment(constraints, action)
                attempt["adjustment"] = {"action": action, "constraints": constraints}
                state.transition(TaskState.CONFIGURED, "prepare recovery attempt")

            return fail("budget_exhausted", "Agent stopped after exhausting its generation budget",
                        {"max_generations": self.budget.max_generations})
        except BudgetExceededError as error:
            return fail("budget_exceeded", str(error), error.error.details)
        except MeshAgentError as error:
            return fail(error.error.code, error.error.message, error.error.details)
        except Exception as error:
            return fail("internal_error", f"{type(error).__name__}: {error}")
