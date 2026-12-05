"""High-level planning with validated, tool-owned numerical constraints."""

from dataclasses import dataclass
import json

from ..errors import ModelOutputError, ValidationError
from ..schemas import MeshTaskSpec
from ..tools import build_default_registry
from .models import ModelClient


PLAN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["strategy", "rationale"],
    "properties": {
        "strategy": {"type": "string", "enum": ["balanced", "quality", "speed"]},
        "rationale": {"type": "string", "minLength": 1},
    },
}


@dataclass(frozen=True)
class AgentPlan:
    task: MeshTaskSpec
    strategy: str
    rationale: str
    steps: tuple[str, ...]

    def to_dict(self):
        return {"task": self.task.to_dict(), "strategy": self.strategy,
                "rationale": self.rationale, "steps": list(self.steps)}


class Planner:
    def __init__(self, registry=None):
        self.registry = registry or build_default_registry()

    def plan(self, task: MeshTaskSpec, model: ModelClient | None = None) -> AgentPlan:
        strategy = "balanced"
        rationale = "Use the validated task constraints and deterministic tool workflow."
        if model is not None:
            prompt = (
                "Choose a high-level meshing strategy. Do not invent or change numerical constraints. "
                "Return only JSON matching the requested schema.\n"
                f"Schema: {json.dumps(PLAN_SCHEMA, ensure_ascii=False)}\n"
                f"Task: {json.dumps(task.to_dict(), ensure_ascii=False)}\n"
                f"Tools: {json.dumps(self.registry.list_tools(), ensure_ascii=False)}"
            )
            response = model.complete(prompt, PLAN_SCHEMA)
            if set(response) != {"strategy", "rationale"}:
                raise ModelOutputError("Planner response must contain only strategy and rationale")
            if response["strategy"] not in {"balanced", "quality", "speed"}:
                raise ModelOutputError("Planner returned an unsupported strategy")
            if not isinstance(response["rationale"], str) or not response["rationale"].strip():
                raise ModelOutputError("Planner rationale must be nonempty")
            strategy = response["strategy"]
            rationale = response["rationale"]
        steps = (
            "analyze_geometry",
            "detect_features",
            "configure_constraints",
            "generate_mesh",
            "evaluate_mesh",
            "diagnose_or_commit",
        )
        return AgentPlan(task, strategy, rationale, steps)
