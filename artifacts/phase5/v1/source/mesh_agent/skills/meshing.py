"""Composable Phase 2 workflows built only from atomic tools."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import ErrorInfo, MeshAgentError
from ..runtime import CandidateStore, TaskState, TaskStateMachine, TrajectoryStore
from ..runtime.files import atomic_write_json
from ..schemas import MeshTaskSpec
from ..tools import build_default_registry
from ..tools.base import ToolContext


@dataclass
class SkillResult:
    status: str
    data: dict[str, Any]
    error: ErrorInfo | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self):
        return {"status": self.status, "data": self.data,
                "error": self.error.to_dict() if self.error else None,
                "attempts": self.attempts}


class GenerateValidatedMeshSkill:
    name = "generate_validated_mesh"
    version = "1.0.0"

    def __init__(self, registry=None, max_attempts: int = 2):
        if type(max_attempts) is not int or not 1 <= max_attempts <= 3:
            raise ValueError("max_attempts must be between 1 and 3")
        self.registry = registry or build_default_registry()
        self.max_attempts = max_attempts

    def run(self, task: MeshTaskSpec, workspace: Path) -> SkillResult:
        workspace = workspace.resolve()
        workspace.mkdir(parents=True, exist_ok=True)
        trajectory_path = workspace / "trajectory.jsonl"
        if trajectory_path.exists():
            raise ValueError(f"Trajectory already exists: {trajectory_path}")
        trajectory = TrajectoryStore(trajectory_path)
        context = ToolContext(workspace, trajectory.record)
        state = TaskStateMachine(task.task_id)
        store = CandidateStore(workspace)
        attempts: list[dict[str, Any]] = []
        report = {"task": task.to_dict(), "status": "failed", "attempts": attempts,
                  "trajectory": trajectory_path.name}

        def finish(result: SkillResult):
            report["status"] = result.status
            report["state"] = state.state.value
            report["state_history"] = state.history
            if result.error:
                report["error"] = result.error.to_dict()
            atomic_write_json(workspace / "report.json", report)
            return result

        def fail(code: str, message: str, details=None):
            if state.state is not TaskState.FAILED:
                state.transition(TaskState.FAILED, message)
            return finish(SkillResult("failed", {"report": "report.json"}, ErrorInfo(code, message, details or {}), attempts))

        analyzed = self.registry.invoke("analyze_geometry", {"case": task.case}, context)
        if analyzed.status != "passed":
            return fail("geometry_analysis_failed", analyzed.error.message, analyzed.error.details)
        report["geometry"] = analyzed.data["geometry"]
        state.transition(TaskState.GEOMETRY_ANALYZED)

        detected = self.registry.invoke("detect_features", {"case": task.case}, context)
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
            configured = self.registry.invoke(tool_name, inputs, context)
            if configured.status != "passed":
                return fail("configuration_failed", configured.error.message, configured.error.details)
            constraints = configured.data["constraints"]
        state.transition(TaskState.CONFIGURED)

        for attempt_index in range(self.max_attempts):
            if state.state in {TaskState.COMMITTED, TaskState.EVALUATED}:
                state.transition(TaskState.CONFIGURED, "prepare retry")
            if attempt_index:
                alternate = "delaunay" if constraints["algorithm"] == "frontal-delaunay" else "frontal-delaunay"
                configured = self.registry.invoke(
                    "set_mesh_algorithm", {"constraints": constraints, "algorithm": alternate}, context,
                )
                if configured.status != "passed":
                    return fail("configuration_failed", configured.error.message, configured.error.details)
                constraints = configured.data["constraints"]

            attempt = {"number": attempt_index + 1, "algorithm": constraints["algorithm"]}
            attempts.append(attempt)
            generated = self.registry.invoke(
                "generate_mesh",
                {"case": task.case, "refine": task.refine, "constraints": constraints,
                 "output_dir": f"work/attempt-{attempt_index + 1}"},
                context,
            )
            attempt["generation"] = generated.to_dict()
            if generated.status != "passed":
                continue
            state.transition(TaskState.CANDIDATE_GENERATED)

            evaluated = self.registry.invoke(
                "evaluate_mesh",
                {"mesh_path": generated.data["candidate"], "case": task.case,
                 "refine": task.refine, "constraints": constraints},
                context,
            )
            attempt["evaluation"] = evaluated.to_dict()
            state.transition(TaskState.EVALUATED)
            diagnosis = self.registry.invoke(
                "locate_bad_elements",
                {"mesh_path": generated.data["candidate"], "case": task.case,
                 "quality_threshold": task.constraints.min_shape_quality
                 if task.constraints.min_shape_quality is not None else 0.20},
                context,
            )
            attempt["diagnosis"] = diagnosis.to_dict()
            evaluation_report = evaluated.data.get("report", {"status": "failed", "failures": []})
            candidate = store.create(workspace / generated.data["candidate"], evaluation_report,
                                     extra_metadata={"task": task.to_dict(), "attempt": attempt_index + 1})
            attempt["candidate_id"] = candidate.candidate_id
            if evaluated.status == "passed":
                store.commit(candidate.candidate_id)
                state.transition(TaskState.COMMITTED)
                data = {"report": "report.json", "mesh": "mesh.msh", "candidate_id": candidate.candidate_id,
                        "metrics": evaluated.metrics, "trajectory": trajectory_path.name}
                report.update(mesh="mesh.msh", candidate_id=candidate.candidate_id, metrics=evaluated.metrics)
                return finish(SkillResult("passed", data, attempts=attempts))
            if attempt_index + 1 < self.max_attempts:
                state.transition(TaskState.CONFIGURED, "retry with alternate surface algorithm")

        return fail("mesh_validation_failed", "No candidate satisfied the task constraints",
                    {"attempts": len(attempts)})
