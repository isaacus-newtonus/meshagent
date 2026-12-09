"""Unvalidated data models are not accepted at tool boundaries.

The Phase 2 protocol uses standard-library dataclasses plus explicit JSON Schema
documents so the core remains independent from Pydantic and transport layers.
"""

from dataclasses import asdict, dataclass, fields
import math
from typing import Any

from .errors import ErrorInfo, ValidationError
from .planar_evaluator import CASES, refinement_boundary


ALGORITHMS = {"frontal-delaunay": 6, "delaunay": 5}


def _reject_unknown(data: dict[str, Any], allowed: set[str], label: str):
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ValidationError(f"Unknown {label} fields: {unknown}")


def _finite_number(value: Any, name: str, *, positive: bool = False) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValidationError(f"{name} must be a finite number")
    if positive and value <= 0:
        raise ValidationError(f"{name} must be positive")
    return float(value)


def _positive_int(value: Any, name: str) -> int:
    if type(value) is not int or value <= 0:
        raise ValidationError(f"{name} must be a positive integer")
    return value


def _unit_interval(value: Any, name: str) -> float:
    number = _finite_number(value, name)
    if not 0 <= number <= 1:
        raise ValidationError(f"{name} must be between 0 and 1")
    return number


@dataclass(frozen=True)
class MeshConstraints:
    global_size_mm: float = 3.5
    local_size_mm: float = 0.75
    transition_distance_mm: float = 5.0
    max_triangles: int | None = None
    min_shape_quality: float | None = None
    max_low_quality_fraction: float | None = None
    timeout_s: float = 30.0
    algorithm: str = "frontal-delaunay"
    random_seed: int = 1

    def __post_init__(self):
        object.__setattr__(self, "global_size_mm", _finite_number(self.global_size_mm, "global_size_mm", positive=True))
        object.__setattr__(self, "local_size_mm", _finite_number(self.local_size_mm, "local_size_mm", positive=True))
        object.__setattr__(self, "transition_distance_mm", _finite_number(self.transition_distance_mm, "transition_distance_mm", positive=True))
        object.__setattr__(self, "timeout_s", _finite_number(self.timeout_s, "timeout_s", positive=True))
        if self.local_size_mm >= self.global_size_mm:
            raise ValidationError("local_size_mm must be smaller than global_size_mm")
        if self.algorithm not in ALGORITHMS:
            raise ValidationError(f"algorithm must be one of {sorted(ALGORITHMS)}")
        if type(self.random_seed) is not int:
            raise ValidationError("random_seed must be an integer")
        if self.max_triangles is not None:
            object.__setattr__(self, "max_triangles", _positive_int(self.max_triangles, "max_triangles"))
        if self.min_shape_quality is not None:
            object.__setattr__(self, "min_shape_quality", _unit_interval(self.min_shape_quality, "min_shape_quality"))
        if self.max_low_quality_fraction is not None:
            object.__setattr__(self, "max_low_quality_fraction", _unit_interval(self.max_low_quality_fraction, "max_low_quality_fraction"))

    @classmethod
    def from_dict(cls, data: dict[str, Any]):
        if not isinstance(data, dict):
            raise ValidationError("constraints must be an object")
        allowed = {field.name for field in fields(cls)}
        _reject_unknown(data, allowed, "constraints")
        return cls(**data)

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class GeometrySpec:
    case: str
    width_mm: float
    height_mm: float
    bounding_box_mm: tuple[float, float, float, float]
    boundaries: tuple[str, ...]
    holes: tuple[dict[str, Any], ...]
    cutouts: tuple[dict[str, Any], ...]
    analytic_area_mm2: float
    features: dict[str, Any]

    @classmethod
    def from_case(cls, case: str):
        if case not in CASES:
            raise ValidationError(f"case must be one of {sorted(CASES)}")
        plate = CASES[case]
        holes = tuple(asdict(hole) for hole in plate.holes)
        cutouts = tuple(asdict(box) for box in plate.cutouts)
        straight_area = plate.width_mm * plate.height_mm - sum(box.area for box in plate.cutouts)
        analytic_area = straight_area - math.pi * sum(hole.radius_mm ** 2 for hole in plate.holes)
        gap_width = None
        if len(plate.obstacles) == 2:
            left, right = sorted(plate.obstacles, key=lambda box: box.x_min)
            gap_width = right.x_min - left.x_max
        feature_scales = [hole.radius_mm for hole in plate.holes]
        if gap_width is not None:
            feature_scales.append(gap_width)
        features = {
            "hole_count": len(plate.holes),
            "has_concave_corner": plate.notch is not None,
            "has_narrow_gap": gap_width is not None,
            "narrow_gap_width_mm": gap_width,
            "boundary_count": len(plate.boundaries),
            "minimum_feature_scale_mm": min(feature_scales) if feature_scales else None,
        }
        return cls(
            case=case,
            width_mm=plate.width_mm,
            height_mm=plate.height_mm,
            bounding_box_mm=(0.0, 0.0, plate.width_mm, plate.height_mm),
            boundaries=plate.boundaries,
            holes=holes,
            cutouts=cutouts,
            analytic_area_mm2=analytic_area,
            features=features,
        )

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class MeshTaskSpec:
    task_id: str
    case: str
    refine: str | None
    constraints: MeshConstraints
    hard_constraints: tuple[str, ...] = ("valid_mesh", "boundary_labels")
    soft_goals: tuple[str, ...] = ()
    missing_info: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()
    source_text: str | None = None

    def __post_init__(self):
        if not isinstance(self.task_id, str) or not self.task_id.strip():
            raise ValidationError("task_id must be a nonempty string")
        if self.case not in CASES:
            raise ValidationError(f"case must be one of {sorted(CASES)}")
        try:
            refinement_boundary(self.case, self.refine)
        except ValueError as error:
            raise ValidationError(str(error)) from error
        if not isinstance(self.constraints, MeshConstraints):
            raise ValidationError("constraints must be MeshConstraints")
        for name in ("hard_constraints", "soft_goals", "missing_info", "assumptions"):
            value = getattr(self, name)
            if not isinstance(value, tuple) or any(not isinstance(item, str) or not item for item in value):
                raise ValidationError(f"{name} must be a tuple of nonempty strings")
        if self.source_text is not None and not isinstance(self.source_text, str):
            raise ValidationError("source_text must be a string or null")

    @classmethod
    def from_dict(cls, data: dict[str, Any]):
        if not isinstance(data, dict):
            raise ValidationError("task must be an object")
        allowed = {"task_id", "case", "refine", "constraints", "hard_constraints",
                   "soft_goals", "missing_info", "assumptions", "source_text"}
        _reject_unknown(data, allowed, "task")
        if "task_id" not in data or "case" not in data:
            raise ValidationError("task_id and case are required")
        constraints = data.get("constraints", {})
        if not isinstance(constraints, dict):
            raise ValidationError("constraints must be an object")
        defaults = {}
        if "local_size_mm" not in constraints:
            defaults["local_size_mm"] = {
                "l-shape": 0.55,
                "narrow-gap": 0.20,
                "narrow-gap-training": 0.24,
                "narrow-gap-validation": 0.20,
                "narrow-gap-unseen": 0.20,
                "narrow-gap-unseen-v2": 0.20,
                "narrow-gap-unseen-v3": 0.20,
            }.get(data["case"], 0.75)
        values = {name: tuple(data.get(name, ())) for name in
                  ("hard_constraints", "soft_goals", "missing_info", "assumptions")}
        return cls(
            task_id=data["task_id"],
            case=data["case"],
            refine=data.get("refine"),
            constraints=MeshConstraints.from_dict(defaults | constraints),
            source_text=data.get("source_text"),
            **values,
        )

    def to_dict(self):
        return {"task_id": self.task_id, "case": self.case, "refine": self.refine,
                "constraints": self.constraints.to_dict(),
                "hard_constraints": list(self.hard_constraints),
                "soft_goals": list(self.soft_goals),
                "missing_info": list(self.missing_info),
                "assumptions": list(self.assumptions),
                "source_text": self.source_text}


@dataclass(frozen=True)
class ToolResult:
    status: str
    data: dict[str, Any]
    error: ErrorInfo | None = None
    artifacts: dict[str, str] | None = None
    metrics: dict[str, Any] | None = None

    def __post_init__(self):
        if self.status not in {"passed", "failed"}:
            raise ValueError("ToolResult status must be passed or failed")

    @classmethod
    def success(cls, data: dict[str, Any], *, artifacts=None, metrics=None):
        return cls("passed", data, artifacts=artifacts or {}, metrics=metrics or {})

    @classmethod
    def failure(cls, error: ErrorInfo, data=None, *, artifacts=None, metrics=None):
        return cls("failed", data or {}, error=error, artifacts=artifacts or {}, metrics=metrics or {})

    def to_dict(self):
        return {"status": self.status, "data": self.data,
                "error": self.error.to_dict() if self.error else None,
                "artifacts": self.artifacts or {}, "metrics": self.metrics or {}}


def constraints_schema() -> dict[str, Any]:
    number = {"type": "number", "exclusiveMinimum": 0}
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "global_size_mm": number,
            "local_size_mm": number,
            "transition_distance_mm": number,
            "max_triangles": {"type": "integer", "minimum": 1},
            "min_shape_quality": {"type": "number", "minimum": 0, "maximum": 1},
            "max_low_quality_fraction": {"type": "number", "minimum": 0, "maximum": 1},
            "timeout_s": number,
            "algorithm": {"type": "string", "enum": sorted(ALGORITHMS)},
            "random_seed": {"type": "integer"},
        },
    }


def task_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["task_id", "case"],
        "properties": {
            "task_id": {"type": "string", "minLength": 1},
            "case": {"type": "string", "enum": sorted(CASES)},
            "refine": {"type": ["string", "null"], "enum": [None, "left", "right"]},
            "constraints": constraints_schema(),
            "hard_constraints": {"type": "array", "items": {"type": "string", "minLength": 1}},
            "soft_goals": {"type": "array", "items": {"type": "string", "minLength": 1}},
            "missing_info": {"type": "array", "items": {"type": "string", "minLength": 1}},
            "assumptions": {"type": "array", "items": {"type": "string", "minLength": 1}},
            "source_text": {"type": ["string", "null"]},
        },
    }


def tool_result_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["status", "data", "error", "artifacts", "metrics"],
        "properties": {
            "status": {"type": "string", "enum": ["passed", "failed"]},
            "data": {"type": "object"},
            "error": {
                "type": ["object", "null"],
                "additionalProperties": False,
                "properties": {
                    "code": {"type": "string"},
                    "message": {"type": "string"},
                    "details": {"type": "object"},
                },
            },
            "artifacts": {"type": "object", "additionalProperties": {"type": "string"}},
            "metrics": {"type": "object"},
        },
    }

