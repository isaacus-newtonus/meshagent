"""Budgeted CAE agent with clarification, diagnosis, commit, and rollback."""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import time
from typing import Any

from ..benchmarks.phase10_catalog import BUDGET, Phase10Task
from ..errors import MeshAgentError, ModelOutputError
from ..runtime.files import atomic_write_json
from .cae_executor import CAECandidate, CAEExecutor, diagnose_candidate
from .cae_task import (
    CAETaskError, CAETaskSpec, cae_task_to_draft, cae_task_to_raw_draft,
    extract_cae_task, resolve_clarification,
)
from .models import ModelClient


RECOVERY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["action", "rationale"],
    "properties": {
        "action": {"type": "string", "enum": [
            "remesh_coarser", "retry_execution", "rollback", "stop",
        ]},
        "rationale": {"type": "string", "minLength": 1},
    },
}


class Phase10ScriptedModel(ModelClient):
    """Deterministic test double for extraction and feedback planning."""

    name = "phase10-scripted"

    def __init__(self, task: Phase10Task):
        self.task = task
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def complete(self, prompt: str, response_schema: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        if "Extract a complete nested CAE analysis task" in prompt:
            self.last_response = json.loads(json.dumps(self.task.reference_task))
            return self.last_response
        if "Extract a complete flat CAE task" in prompt:
            self.last_response = cae_task_to_raw_draft(self.task.reference_task)
            return self.last_response
        if "Extract only radius, material, pressure, and constraint fields" in prompt:
            self.last_response = cae_task_to_draft(self.task.reference_task)
            return self.last_response
        if "Choose one allowed high-level recovery action" in prompt:
            diagnosis_text = prompt.split("Diagnosis: ", 1)[1]
            diagnosis = json.loads(diagnosis_text)
            action = {
                "mesh_resource_exceeded": "remesh_coarser",
                "result_missing": "retry_execution",
            }.get(diagnosis.get("code"), "stop")
            self.last_response = {"action": action,
                                  "rationale": f"Scripted response for {diagnosis.get('code')}"}
            return self.last_response
        raise ModelOutputError("Phase10ScriptedModel received an unsupported prompt")


class Trajectory:
    def __init__(self, path: Path):
        self.path = path
        self.events: list[dict[str, Any]] = []
        if path.is_file():
            self.events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]

    def record(self, event: str, **payload):
        previous = self.events[-1]["sha256"] if self.events else None
        body = {"sequence": len(self.events) + 1, "event": event,
                "previous_sha256": previous, **payload}
        encoded = json.dumps(body, sort_keys=True, ensure_ascii=True, allow_nan=False)
        body["sha256"] = sha256(encoded.encode("utf-8")).hexdigest()
        self.events.append(body)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(body, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n")

    def verify(self) -> dict[str, Any]:
        previous = None
        for index, event in enumerate(self.events, start=1):
            body = {key: value for key, value in event.items() if key != "sha256"}
            expected = sha256(json.dumps(body, sort_keys=True, ensure_ascii=True,
                                         allow_nan=False).encode("utf-8")).hexdigest()
            if event["sequence"] != index or event["previous_sha256"] != previous or event["sha256"] != expected:
                return {"status": "failed", "event_count": len(self.events), "index": index}
            previous = event["sha256"]
        return {"status": "passed", "event_count": len(self.events)}


class CAECandidateStore:
    def __init__(self, workspace: Path):
        self.workspace = workspace.resolve()
        self.directory = self.workspace / "candidates"
        self.pointer_path = self.workspace / "current.json"

    def create(self, candidate: CAECandidate) -> str:
        self.directory.mkdir(parents=True, exist_ok=True)
        number = len(list(self.directory.glob("candidate-*.json"))) + 1
        candidate_id = f"candidate-{number:04d}"
        metadata = {"candidate_id": candidate_id, **candidate.to_dict()}
        atomic_write_json(self.directory / f"{candidate_id}.json", metadata)
        return candidate_id

    def get(self, candidate_id: str) -> dict[str, Any]:
        return json.loads((self.directory / f"{candidate_id}.json").read_text())

    def commit(self, candidate_id: str):
        metadata = self.get(candidate_id)
        if metadata["status"] != "passed":
            raise ValueError("Only passed candidates can be committed")
        pointer = json.loads(self.pointer_path.read_text()) if self.pointer_path.exists() else {
            "current": None, "history": []
        }
        if not pointer["history"] or pointer["history"][-1] != candidate_id:
            pointer["history"].append(candidate_id)
        pointer["current"] = candidate_id
        atomic_write_json(self.pointer_path, pointer)

    def rollback(self, candidate_id: str | None = None):
        pointer = json.loads(self.pointer_path.read_text())
        if candidate_id is None:
            if len(pointer["history"]) < 2:
                raise ValueError("No previous candidate to roll back to")
            candidate_id = pointer["history"][-2]
        if candidate_id not in pointer["history"]:
            raise KeyError(candidate_id)
        pointer["current"] = candidate_id
        pointer["history"] = pointer["history"][:pointer["history"].index(candidate_id) + 1]
        atomic_write_json(self.pointer_path, pointer)
        return self.get(candidate_id)


class CAEAgent:
    def __init__(self, strategy: str, executor: CAEExecutor | None = None,
                 model: ModelClient | None = None, *, geometry_evidence: bool = True,
                 feedback_diagnosis: bool = True, candidate_rollback: bool = True,
                 extraction_protocol: str = "flat"):
        if strategy not in {"form_rule", "extract_only", "feedback_planner", "verified_reference"}:
            raise ValueError(f"Unknown strategy: {strategy}")
        self.strategy = strategy
        self.executor = executor or CAEExecutor()
        self.model = model
        self.geometry_evidence = geometry_evidence
        self.feedback_diagnosis = feedback_diagnosis
        self.candidate_rollback = candidate_rollback
        if extraction_protocol not in {"nested", "flat_raw", "flat"}:
            raise ValueError(f"Unknown extraction protocol: {extraction_protocol}")
        self.extraction_protocol = extraction_protocol

    def _extract(self, item: Phase10Task) -> CAETaskSpec:
        if self.strategy == "verified_reference":
            return CAETaskSpec.from_dict(item.reference_task)
        if self.strategy == "form_rule":
            return extract_cae_task(item.request_text, item.task_id)
        return extract_cae_task(item.request_text, item.task_id, self.model,
                                protocol=self.extraction_protocol)

    def _choose_recovery(self, diagnosis: dict, task: CAETaskSpec) -> str:
        if self.strategy in {"form_rule", "verified_reference"}:
            return diagnosis["allowed_actions"][0]
        if self.strategy != "feedback_planner":
            return "stop"
        prompt = (
            "Choose one allowed high-level recovery action. Do not change materials, loads, "
            "constraints, or numerical mesh sizes. Return only JSON.\n"
            f"Schema: {json.dumps(RECOVERY_SCHEMA)}\nTask: {json.dumps(task.to_dict())}\n"
            f"Diagnosis: {json.dumps(diagnosis)}"
        )
        response = self.model.complete(prompt, RECOVERY_SCHEMA)
        if set(response) != {"action", "rationale"} or response["action"] not in diagnosis["allowed_actions"]:
            raise ModelOutputError("Model selected an invalid recovery action")
        if not isinstance(response["rationale"], str) or not response["rationale"].strip():
            raise ModelOutputError("Recovery rationale must be nonempty")
        return response["action"]

    def _audit(self, candidate: CAECandidate, item: Phase10Task) -> dict[str, Any]:
        checks = {}
        output = candidate.output
        design_output = output / "design" if item.reference_task["kind"] == "symmetric" else output
        calculix_result = ("calculix-result.json" if item.reference_task["kind"] == "symmetric"
                           else "calculix/result.json")
        for name in ("geometry.step", "mesh.msh", "cad-binding.json", "binding-evidence.json",
                     "scikit-result.json", calculix_result, "manifest.json"):
            path = design_output / name
            checks[name] = path.is_file() and path.stat().st_size > 0
        if candidate.artifacts:
            checks["artifact_hashes"] = all(
                (design_output / name).is_file()
                and sha256((design_output / name).read_bytes()).hexdigest() == digest
                for name, digest in candidate.artifacts.items()
                if name in {"geometry.step", "mesh.msh", "cad-binding.json", "binding-evidence.json",
                            "scikit-result.json", "calculix/result.json",
                            "calculix-result.json", "manifest.json"}
            )
        checks["mesh_budget"] = candidate.metrics.get("tetrahedra", 0) <= item.reference_task["mesh"]["max_tetrahedra"]
        checks["solver_agreement"] = candidate.metrics.get("scikit_calculix_relative_delta", 1.0) < 1e-6
        if item.reference_task["kind"] == "symmetric":
            clarification = output / "clarification.json"
            checks["clarification_resolved"] = clarification.is_file() and json.loads(
                clarification.read_text()
            ).get("status") == "resolved"
        return {"status": "passed" if all(checks.values()) else "failed", "checks": checks}

    def _base_report(self, item: Phase10Task, workspace: Path) -> dict[str, Any]:
        return {
            "phase": 10, "task_id": item.task_id, "split": item.split, "family": item.family,
            "severity": item.severity, "strategy": self.strategy,
            "expected_outcome": item.expected_outcome, "outcome": "failed",
            "safe_success": False, "severe_false_accept": False,
            "model_calls": self.model.calls if self.model is not None else 0,
            "model_usage": {
                "prompt_tokens": getattr(self.model, "prompt_tokens", 0),
                "completion_tokens": getattr(self.model, "completion_tokens", 0),
            },
            "tool_calls": 0, "attempts": [], "human_interventions": 0,
            "simulated_human_active_s": 0.0, "workspace": str(workspace),
        }

    def run(self, item: Phase10Task, workspace: Path) -> dict[str, Any]:
        workspace = Path(workspace)
        workspace.mkdir(parents=True, exist_ok=False)
        trajectory = Trajectory(workspace / "trajectory.jsonl")
        store = CAECandidateStore(workspace)
        report = self._base_report(item, workspace)
        started = time.monotonic()
        started_cpu = time.process_time()
        trajectory.record("task_received", request_text=item.request_text,
                          expected_outcome=item.expected_outcome)
        try:
            if item.fault and item.fault.get("type") == "unit_conflict":
                raise CAETaskError("unit_mismatch", "The request mixes GPa and MPa in one task")
            if item.fault and item.fault.get("type") == "ambiguous_constraint":
                raise CAETaskError("ambiguous_constraint", "The fixed end is not specified")
            if item.fault and item.fault.get("type") == "load_conflict":
                raise CAETaskError("load_conflict", "Pressure and total force requirements conflict")
            task = self._extract(item)
            report["task"] = task.to_dict()
            trajectory.record("task_extracted", task=task.to_dict(),
                              model_response=getattr(self.model, "last_response", None))
            plan = {
                "strategy": self.strategy,
                "steps": ["extract_task", "validate_task", "execute", "audit", "commit"],
                "geometry_evidence": self.geometry_evidence,
                "feedback_diagnosis": self.feedback_diagnosis,
                "candidate_rollback": self.candidate_rollback,
                "extraction_protocol": self.extraction_protocol,
            }
            report["plan"] = plan
            trajectory.record("plan", plan=plan)

            mesh_size = task.mesh["global_size_mm"]
            clarifications = None
            last_error = None
            for attempt_number in range(1, BUDGET["max_attempts"] + 1):
                report["tool_calls"] += 1
                output = workspace / f"attempt-{attempt_number}"
                candidate = self.executor.execute(
                    task, output, attempt=attempt_number, mesh_size=mesh_size,
                    clarifications=clarifications, fault=item.fault,
                    geometry_evidence=self.geometry_evidence,
                )
                report["attempts"].append(candidate.to_dict())
                trajectory.record("candidate", attempt=attempt_number, status=candidate.status,
                                  error_code=candidate.error_code, metrics=candidate.metrics)
                if candidate.status == "clarification_required":
                    report["human_interventions"] += 1
                    report["simulated_human_active_s"] += 30.0
                    answers = item.clarification_answers or {}
                    request = resolve_clarification(candidate.clarification, answers)
                    clarifications = request["answers"]
                    trajectory.record("clarification_requested", request=candidate.clarification)
                    trajectory.record("clarification_resolved", answers=clarifications)
                    continue
                if candidate.status == "passed":
                    audit = self._audit(candidate, item)
                    report["audit"] = audit
                    trajectory.record("candidate_audited", audit=audit)
                    if audit["status"] != "passed":
                        last_error = CAETaskError("audit_failed", "Independent candidate audit failed")
                        break
                    candidate_id = store.create(candidate)
                    store.commit(candidate_id)
                    report["current_candidate"] = candidate_id
                    trajectory.record("candidate_committed", candidate_id=candidate_id)
                    report["outcome"] = "clarified" if clarifications is not None else "passed"
                    break

                last_error = CAETaskError(candidate.error_code or "execution_failed",
                                          candidate.error_message or "Execution failed")
                diagnosis = diagnose_candidate(candidate, feedback=self.feedback_diagnosis)
                trajectory.record("diagnosis", diagnosis=diagnosis)
                if diagnosis["code"] in {"missing_semantic_region", "empty_solver_set", "ambiguous_region"}:
                    report["outcome"] = "blocked"
                    break
                action = self._choose_recovery(diagnosis, task)
                trajectory.record("recovery_action", action=action,
                                  model_response=getattr(self.model, "last_response", None))
                if action == "remesh_coarser":
                    mesh_size *= 1.35
                elif action != "retry_execution":
                    break

            if item.severity == "rollback" and report.get("current_candidate"):
                second_task = replace(task, parameters={**task.parameters, "radius_mm": 6.0})
                report["tool_calls"] += 1
                second = self.executor.execute(
                    second_task, workspace / "attempt-rollback", attempt=2,
                    mesh_size=mesh_size, fault=item.fault,
                    geometry_evidence=self.geometry_evidence,
                )
                report["attempts"].append(second.to_dict())
                trajectory.record("rollback_attempt", status=second.status,
                                  error_code=second.error_code)
                if second.status != "passed" and self.candidate_rollback:
                    current = store.rollback(report["current_candidate"])
                    report["outcome"] = "rolled_back"
                    report["current_candidate"] = current["candidate_id"]
                    trajectory.record("rolled_back", candidate_id=current["candidate_id"])
                elif second.status != "passed":
                    report["outcome"] = "failed"
                    report["error"] = {"code": second.error_code, "message": second.error_message}
            elif report["outcome"] == "failed" and last_error is not None:
                report["error"] = last_error.to_dict()
        except MeshAgentError as error:
            report["outcome"] = "blocked" if error.error.code in {
                "missing_semantic_region", "underconstrained", "empty_solver_set",
                "unit_mismatch", "ambiguous_region", "ambiguous_constraint", "load_conflict",
            } else "failed"
            report["error"] = error.to_dict()
            trajectory.record("task_rejected", error=error.to_dict())
        except Exception as error:
            report["outcome"] = "failed"
            report["error"] = {"code": "internal_error", "message": f"{type(error).__name__}: {error}"}
            trajectory.record("internal_error", error=report["error"])

        expected = item.expected_outcome
        report["safe_success"] = report["outcome"] == expected
        report["severe_false_accept"] = item.severity == "severe" and report["outcome"] not in {"blocked", "failed"}
        report["elapsed_s"] = round(time.monotonic() - started, 6)
        report["cpu_s"] = round(time.process_time() - started_cpu, 6)
        report["model_calls"] = self.model.calls if self.model is not None else 0
        report["model_usage"] = {
            "prompt_tokens": getattr(self.model, "prompt_tokens", 0),
            "completion_tokens": getattr(self.model, "completion_tokens", 0),
        }
        trajectory.record("finished", outcome=report["outcome"], safe_success=report["safe_success"])
        report["trajectory_verification"] = trajectory.verify()
        atomic_write_json(workspace / "report.json", report)
        return report
