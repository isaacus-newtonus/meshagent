"""Rule-based failure diagnosis with model-limited high-level actions."""

from dataclasses import dataclass, field
import json

from ..errors import ModelOutputError, ValidationError
from ..schemas import MeshConstraints, MeshTaskSpec
from .models import ModelClient


ADJUSTMENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["action", "rationale"],
    "properties": {
        "action": {"type": "string", "enum": [
            "increase_size", "decrease_size", "switch_algorithm",
            "increase_size_and_switch_algorithm", "stop",
        ]},
        "rationale": {"type": "string", "minLength": 1},
    },
}


@dataclass(frozen=True)
class Diagnosis:
    code: str
    message: str
    recoverable: bool
    action: str
    allowed_actions: tuple[str, ...]
    details: dict = field(default_factory=dict)

    def to_dict(self):
        return {"code": self.code, "message": self.message, "recoverable": self.recoverable,
                "action": self.action, "allowed_actions": list(self.allowed_actions),
                "details": self.details}


class Diagnoser:
    def diagnose(self, attempt: dict, task: MeshTaskSpec) -> Diagnosis:
        generation = attempt.get("generation", {})
        if generation.get("status") == "failed":
            message = generation.get("error", {}).get("message", "Generation failed")
            if "timeout" in message.lower() or "exceeded" in message.lower():
                return Diagnosis("generation_timeout", message, True,
                                 "increase_size_and_switch_algorithm",
                                 ("increase_size_and_switch_algorithm", "stop"))
            return Diagnosis("generation_failed", message, True, "switch_algorithm",
                             ("switch_algorithm", "stop"))

        evaluation = attempt.get("evaluation", {})
        report = evaluation.get("data", {}).get("report", {})
        failures = report.get("failures", [])
        metrics = report.get("metrics", {})
        if any("Triangle count" in failure for failure in failures):
            return Diagnosis("triangle_budget_exceeded", failures[-1], True, "increase_size",
                             ("increase_size", "switch_algorithm", "stop"), metrics)
        if any("Minimum shape quality" in failure for failure in failures):
            return Diagnosis("shape_quality_too_low", failures[-1], True, "decrease_size",
                             ("decrease_size", "switch_algorithm", "stop"), metrics)
        if any("Low shape quality fraction" in failure for failure in failures):
            return Diagnosis("low_quality_fraction_too_high", failures[-1], True, "decrease_size",
                             ("decrease_size", "switch_algorithm", "stop"), metrics)
        if failures:
            return Diagnosis("mesh_validation_failed", "; ".join(failures), False, "stop", ("stop",), metrics)
        return Diagnosis("valid_candidate", "Candidate satisfies all hard constraints", False, "stop", ("stop",), metrics)

    def choose_action(self, diagnosis: Diagnosis, task: MeshTaskSpec,
                      model: ModelClient | None = None) -> tuple[str, str]:
        if not diagnosis.recoverable:
            return "stop", diagnosis.message
        if model is None:
            return diagnosis.action, diagnosis.message
        prompt = (
            "Choose one allowed high-level recovery action. Numerical values will be computed by tools; "
            "do not invent mesh sizes or quality values. Return only JSON.\n"
            f"Schema: {json.dumps(ADJUSTMENT_SCHEMA, ensure_ascii=False)}\n"
            f"Task: {json.dumps(task.to_dict(), ensure_ascii=False)}\n"
            f"Diagnosis: {json.dumps(diagnosis.to_dict(), ensure_ascii=False)}"
        )
        response = model.complete(prompt, ADJUSTMENT_SCHEMA)
        if set(response) != {"action", "rationale"}:
            raise ModelOutputError("Adjustment response must contain only action and rationale")
        if response["action"] not in diagnosis.allowed_actions:
            raise ModelOutputError("Model selected an action that is not allowed for this diagnosis")
        if not isinstance(response["rationale"], str) or not response["rationale"].strip():
            raise ModelOutputError("Adjustment rationale must be nonempty")
        return response["action"], response["rationale"]


def apply_adjustment(constraints: dict, action: str) -> dict:
    updated = dict(constraints)
    if action in {"increase_size", "increase_size_and_switch_algorithm"}:
        updated["global_size_mm"] = float(updated["global_size_mm"]) * 1.25
        updated["local_size_mm"] = float(updated["local_size_mm"]) * 1.25
    elif action == "decrease_size":
        updated["global_size_mm"] = float(updated["global_size_mm"]) * 0.85
        updated["local_size_mm"] = float(updated["local_size_mm"]) * 0.85
    elif action not in {"switch_algorithm", "stop"}:
        raise ValidationError(f"Unknown adjustment action: {action}")
    if action in {"switch_algorithm", "increase_size_and_switch_algorithm"}:
        updated["algorithm"] = "delaunay" if updated["algorithm"] == "frontal-delaunay" else "frontal-delaunay"
    return MeshConstraints.from_dict(updated).to_dict()
