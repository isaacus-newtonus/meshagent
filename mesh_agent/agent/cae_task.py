"""Structured CAE task extraction, validation, and clarification for Phase 10."""

from dataclasses import asdict, dataclass, fields
from hashlib import sha256
import json
import re
from typing import Any

from ..errors import MeshAgentError, ModelOutputError, TaskClarificationError
from .models import ModelClient


class CAETaskError(MeshAgentError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(code, message, details or {})


def _fail(code: str, message: str, details=None):
    raise CAETaskError(code, message, details or {})


def _finite(value: Any, name: str, *, positive: bool = False) -> float:
    if type(value) not in (int, float) or not __import__("math").isfinite(value):
        _fail("validation_error", f"{name} must be a finite number")
    if positive and value <= 0:
        _fail("validation_error", f"{name} must be positive")
    return float(value)


def _positive_int(value: Any, name: str) -> int:
    if type(value) is not int or value <= 0:
        _fail("validation_error", f"{name} must be a positive integer")
    return value


def _string_tuple(value: Any, name: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        _fail("validation_error", f"{name} must be an array of nonempty strings")
    return tuple(value)


@dataclass(frozen=True)
class CAETaskSpec:
    task_id: str
    kind: str
    template_version: str
    parameters: dict[str, Any]
    units: str
    physics: str
    material: dict[str, Any]
    load: dict[str, Any]
    constraints: dict[str, tuple[int, ...]]
    targets: tuple[str, ...]
    mesh: dict[str, Any]
    sources: tuple[str, ...]
    assumptions: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.task_id, str) or not self.task_id.strip():
            _fail("validation_error", "task_id must be a nonempty string")
        if self.kind not in {"plate", "symmetric", "external"}:
            _fail("unsupported_task", f"Unsupported CAE task kind: {self.kind}")
        if not isinstance(self.template_version, str) or not self.template_version:
            _fail("validation_error", "template_version is required")
        if not isinstance(self.parameters, dict) or not isinstance(self.material, dict):
            _fail("validation_error", "parameters and material must be objects")
        if not isinstance(self.load, dict) or not isinstance(self.mesh, dict):
            _fail("validation_error", "load and mesh must be objects")
        if not isinstance(self.constraints, dict):
            _fail("validation_error", "constraints must be an object")
        object.__setattr__(self, "targets", _string_tuple(self.targets, "targets"))
        object.__setattr__(self, "sources", _string_tuple(self.sources, "sources"))
        object.__setattr__(self, "assumptions", _string_tuple(self.assumptions, "assumptions"))
        self.validate()

    def validate(self):
        if self.units != "N-mm-MPa":
            _fail("unit_mismatch", f"Unsupported or mixed unit system: {self.units}")
        if self.physics != "linear_elasticity":
            _fail("unsupported_physics", f"Unsupported physics: {self.physics}")
        if not self.sources:
            _fail("validation_error", "At least one task source is required")

        radius = _finite(self.parameters.get("radius_mm"), "radius_mm", positive=True)
        if not 2.0 <= radius <= 8.0:
            _fail("validation_error", "radius_mm must be within the frozen 2–8 mm domain")
        for name, expected in (("length_mm", 40.0), ("width_mm", 24.0), ("thickness_mm", 6.0)):
            if not __import__("math").isclose(
                _finite(self.parameters.get(name), name, positive=True), expected, abs_tol=1e-12
            ):
                _fail("unsupported_geometry", f"Phase 10 only supports the frozen {expected:g} mm {name}")
        if self.kind == "symmetric":
            centers = self.parameters.get("hole_centers")
            if not isinstance(centers, list) or len(centers) != 2:
                _fail("validation_error", "symmetric tasks require exactly two hole centers")
            left, right = centers
            if not __import__("math").isclose(left[0] + right[0], 40.0, abs_tol=1e-9):
                _fail("validation_error", "hole centers must be symmetric about the plate mid-plane")
            if not all(__import__("math").isclose(center[1], 12.0, abs_tol=1e-9) for center in centers):
                _fail("validation_error", "hole centers must lie on the plate mid-width")

        young = _finite(self.material.get("youngs_modulus_mpa"), "youngs_modulus_mpa", positive=True)
        poisson = _finite(self.material.get("poisson_ratio"), "poisson_ratio")
        if not __import__("math").isclose(young, 210000.0, rel_tol=1e-12) or not __import__("math").isclose(
            poisson, 0.3, abs_tol=1e-12
        ):
            _fail("unsupported_material", "Phase 10 currently supports only the frozen steel material")
        if self.load.get("type") != "uniform_axial_traction" or self.load.get("region") != "load_end":
            _fail("unsupported_load", "Only uniform axial traction on load_end is supported")
        _finite(self.load.get("pressure_mpa"), "pressure_mpa", positive=True)
        if self.load.get("policy") not in {"constant_pressure", "constant_force"}:
            _fail("unsupported_load", "Unsupported load policy")

        if not self.constraints:
            _fail("underconstrained", "At least one physical constraint is required")
        normalized = {}
        for name, dofs in self.constraints.items():
            if name != "fixed_end" or list(dofs) != [1, 2, 3]:
                _fail("unsupported_constraint", f"Unsupported or incomplete constraint: {name}")
            normalized[name] = (1, 2, 3)
        object.__setattr__(self, "constraints", normalized)

        supported = {
            "plate": {"end_mean_ux_mm", "annulus_mean_sigma_xx_mpa"},
            "external": {"end_mean_ux_mm", "annulus_mean_sigma_xx_mpa"},
            "symmetric": {"end_mean_ux_mm", "left_annulus_sigma_xx_mpa", "right_annulus_sigma_xx_mpa"},
        }[self.kind]
        if not self.targets or not set(self.targets) <= supported:
            _fail("unsupported_target", f"Targets must be a nonempty subset of {sorted(supported)}")
        if self.mesh.get("element") != "C3D4":
            _fail("unsupported_mesh", "Only C3D4 is supported")
        _finite(self.mesh.get("global_size_mm"), "global_size_mm", positive=True)
        _positive_int(self.mesh.get("max_tetrahedra"), "max_tetrahedra")

    @classmethod
    def from_dict(cls, data: dict[str, Any]):
        if not isinstance(data, dict):
            _fail("validation_error", "CAE task must be an object")
        allowed = {field.name for field in fields(cls)}
        unknown = sorted(set(data) - allowed)
        if unknown:
            _fail("validation_error", f"Unknown CAE task fields: {unknown}")
        required = {
            "task_id", "kind", "template_version", "parameters", "units", "physics",
            "material", "load", "constraints", "targets", "mesh", "sources",
        }
        missing = sorted(required - set(data))
        if missing:
            raise TaskClarificationError(missing, "CAE task is missing required fields")
        return cls(
            task_id=data["task_id"], kind=data["kind"], template_version=data["template_version"],
            parameters=data["parameters"], units=data["units"], physics=data["physics"],
            material=data["material"], load=data["load"], constraints=data["constraints"],
            targets=data["targets"], mesh=data["mesh"], sources=data["sources"],
            assumptions=data.get("assumptions", ()),
        )

    def to_dict(self):
        return asdict(self)


def cae_task_schema() -> dict[str, Any]:
    number = {"type": "number"}
    positive = {"type": "number", "exclusiveMinimum": 0}
    target_names = [
        "end_mean_ux_mm", "annulus_mean_sigma_xx_mpa",
        "left_annulus_sigma_xx_mpa", "right_annulus_sigma_xx_mpa",
    ]
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "task_id", "kind", "template_version", "parameters", "units", "physics",
            "material", "load", "constraints", "targets", "mesh", "sources",
        ],
        "properties": {
            "task_id": {"type": "string", "minLength": 1},
            "kind": {"type": "string", "enum": ["plate", "symmetric", "external"]},
            "template_version": {
                "type": "string", "enum": ["perforated-plate-v6", "symmetric-plate-v1"],
            },
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["radius_mm", "length_mm", "width_mm", "thickness_mm", "frame"],
                "properties": {
                    "radius_mm": positive,
                    "length_mm": positive,
                    "width_mm": positive,
                    "thickness_mm": positive,
                    "frame": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["rotation", "translation"],
                        "properties": {
                            "rotation": {
                                "type": "array", "minItems": 3, "maxItems": 3,
                                "items": {"type": "array", "minItems": 3, "maxItems": 3,
                                          "items": number},
                            },
                            "translation": {"type": "array", "minItems": 3, "maxItems": 3,
                                            "items": number},
                        },
                    },
                    "hole_centers": {
                        "type": "array", "minItems": 2, "maxItems": 2,
                        "items": {"type": "array", "minItems": 2, "maxItems": 2,
                                  "items": number},
                    },
                },
            },
            "units": {"type": "string", "enum": ["N-mm-MPa"]},
            "physics": {"type": "string", "enum": ["linear_elasticity"]},
            "material": {
                "type": "object",
                "additionalProperties": False,
                "required": ["youngs_modulus_mpa", "poisson_ratio"],
                "properties": {
                    "youngs_modulus_mpa": positive,
                    "poisson_ratio": {"type": "number", "minimum": 0, "maximum": 0.5},
                },
            },
            "load": {
                "type": "object",
                "additionalProperties": False,
                "required": ["type", "pressure_mpa", "policy", "region"],
                "properties": {
                    "type": {"type": "string", "enum": ["uniform_axial_traction"]},
                    "pressure_mpa": positive,
                    "policy": {"type": "string", "enum": ["constant_pressure", "constant_force"]},
                    "region": {"type": "string", "enum": ["load_end"]},
                },
            },
            "constraints": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "fixed_end": {"type": "array", "minItems": 3, "maxItems": 3,
                                  "items": {"type": "integer", "enum": [1, 2, 3]}},
                },
            },
            "targets": {
                "type": "array", "minItems": 1,
                "items": {"type": "string", "enum": target_names},
            },
            "mesh": {
                "type": "object",
                "additionalProperties": False,
                "required": ["element", "global_size_mm", "max_tetrahedra"],
                "properties": {
                    "element": {"type": "string", "enum": ["C3D4"]},
                    "global_size_mm": positive,
                    "max_tetrahedra": {"type": "integer", "minimum": 1},
                },
            },
            "sources": {"type": "array", "items": {"type": "string", "minLength": 1},
                        "minItems": 1},
            "assumptions": {"type": "array", "items": {"type": "string", "minLength": 1}},
        },
    }


def cae_extraction_schema() -> dict[str, Any]:
    """Minimal model-facing draft; deterministic code owns geometry and defaults."""
    nullable_number = {"type": ["number", "null"]}
    target_names = [
        "end_mean_ux_mm", "annulus_mean_sigma_xx_mpa",
        "left_annulus_sigma_xx_mpa", "right_annulus_sigma_xx_mpa",
    ]
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "radius_mm", "youngs_modulus_mpa", "poisson_ratio", "pressure_mpa",
            "fixed_end_dofs", "assumptions",
        ],
        "properties": {
            "radius_mm": nullable_number,
            "youngs_modulus_mpa": nullable_number,
            "poisson_ratio": nullable_number,
            "pressure_mpa": nullable_number,
            "fixed_end_dofs": {
                "type": "array",
                "items": {"type": "integer", "enum": [1, 2, 3]},
            },
            "assumptions": {"type": "array", "items": {"type": "string", "minLength": 1}},
        },
    }


def cae_raw_flat_schema() -> dict[str, Any]:
    """Strict flat schema: the model must supply every variable field."""
    positive = {"type": "number", "exclusiveMinimum": 0}
    number = {"type": "number"}
    target_names = [
        "end_mean_ux_mm", "annulus_mean_sigma_xx_mpa",
        "left_annulus_sigma_xx_mpa", "right_annulus_sigma_xx_mpa",
    ]
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "task_id", "kind", "template_version", "radius_mm", "dimensions_mm",
            "hole_centers_mm", "frame_rotation", "frame_translation",
            "youngs_modulus_mpa", "poisson_ratio", "pressure_mpa", "fixed_end_dofs",
            "targets", "global_size_mm", "max_tetrahedra", "assumptions",
        ],
        "properties": {
            "task_id": {"type": "string", "minLength": 1},
            "kind": {"type": "string", "enum": ["plate", "symmetric", "external"]},
            "template_version": {
                "type": "string", "enum": ["perforated-plate-v6", "symmetric-plate-v1"],
            },
            "radius_mm": positive,
            "dimensions_mm": {"type": "array", "minItems": 3, "maxItems": 3,
                              "items": positive},
            "hole_centers_mm": {
                "type": "array",
                "items": {"type": "array", "minItems": 2, "maxItems": 2,
                          "items": number},
            },
            "frame_rotation": {
                "type": "array", "minItems": 3, "maxItems": 3,
                "items": {"type": "array", "minItems": 3, "maxItems": 3,
                          "items": number},
            },
            "frame_translation": {"type": "array", "minItems": 3, "maxItems": 3,
                                  "items": number},
            "youngs_modulus_mpa": positive,
            "poisson_ratio": {"type": "number", "minimum": 0, "maximum": 0.5},
            "pressure_mpa": positive,
            "fixed_end_dofs": {"type": "array",
                               "items": {"type": "integer", "enum": [1, 2, 3]}},
            "targets": {"type": "array", "minItems": 1,
                        "items": {"type": "string", "enum": target_names}},
            "global_size_mm": positive,
            "max_tetrahedra": {"type": "integer", "minimum": 1},
            "assumptions": {"type": "array", "items": {"type": "string", "minLength": 1}},
        },
    }


def cae_task_to_raw_draft(task: dict[str, Any]) -> dict[str, Any]:
    parameters = task["parameters"]
    return {
        "task_id": task["task_id"],
        "kind": task["kind"],
        "template_version": task["template_version"],
        "radius_mm": parameters["radius_mm"],
        "dimensions_mm": [parameters["length_mm"], parameters["width_mm"],
                          parameters["thickness_mm"]],
        "hole_centers_mm": parameters.get("hole_centers", []),
        "frame_rotation": parameters["frame"]["rotation"],
        "frame_translation": parameters["frame"]["translation"],
        "youngs_modulus_mpa": task["material"]["youngs_modulus_mpa"],
        "poisson_ratio": task["material"]["poisson_ratio"],
        "pressure_mpa": task["load"]["pressure_mpa"],
        "fixed_end_dofs": list(task["constraints"].get("fixed_end", [])),
        "targets": list(task["targets"]),
        "global_size_mm": task["mesh"]["global_size_mm"],
        "max_tetrahedra": task["mesh"]["max_tetrahedra"],
        "assumptions": list(task.get("assumptions", [])),
    }


def cae_task_from_raw_draft(draft: dict[str, Any], task_id: str) -> CAETaskSpec:
    if not isinstance(draft, dict):
        _fail("validation_error", "Raw flat CAE draft must be an object")
    allowed = set(cae_raw_flat_schema()["required"])
    unknown = sorted(set(draft) - allowed)
    missing = sorted(allowed - set(draft))
    if unknown:
        _fail("validation_error", f"Unknown raw flat fields: {unknown}")
    if missing:
        _fail("validation_error", f"Missing raw flat fields: {missing}")
    if draft["task_id"] != task_id:
        _fail("model_output_error", f"Model changed task_id to {draft['task_id']}")
    kind = draft["kind"]
    if kind not in {"plate", "symmetric", "external"}:
        _fail("unsupported_task", f"Unsupported CAE task kind: {kind}")
    dimensions = draft["dimensions_mm"]
    if not isinstance(dimensions, list) or len(dimensions) != 3:
        _fail("validation_error", "dimensions_mm must contain length, width, and thickness")
    length, width, thickness = [_finite(value, "dimensions_mm", positive=True)
                                for value in dimensions]
    dofs = draft["fixed_end_dofs"]
    constraints = {} if dofs == [] else {"fixed_end": [1, 2, 3]} if dofs == [1, 2, 3] else None
    if constraints is None:
        _fail("unsupported_constraint", f"Unsupported fixed-end DOFs: {dofs}")
    parameters = {
        "radius_mm": _finite(draft["radius_mm"], "radius_mm", positive=True),
        "length_mm": length, "width_mm": width, "thickness_mm": thickness,
        "frame": {"rotation": draft["frame_rotation"],
                  "translation": draft["frame_translation"]},
    }
    if kind == "symmetric":
        parameters["hole_centers"] = draft["hole_centers_mm"]
    elif draft["hole_centers_mm"]:
        _fail("validation_error", "hole_centers_mm must be empty for plate/external tasks")
    return CAETaskSpec(
        task_id=task_id,
        kind=kind,
        template_version=draft["template_version"],
        parameters=parameters,
        units="N-mm-MPa",
        physics="linear_elasticity",
        material={"youngs_modulus_mpa": draft["youngs_modulus_mpa"],
                  "poisson_ratio": draft["poisson_ratio"]},
        load={"type": "uniform_axial_traction", "pressure_mpa": draft["pressure_mpa"],
              "policy": "constant_pressure", "region": "load_end"},
        constraints=constraints,
        targets=draft["targets"],
        mesh={"element": "C3D4", "global_size_mm": draft["global_size_mm"],
              "max_tetrahedra": draft["max_tetrahedra"]},
        sources=["natural_language"],
        assumptions=draft["assumptions"],
    )


def cae_task_to_draft(task: dict[str, Any]) -> dict[str, Any]:
    """Convert a verified task to the minimal draft used by scripted models."""
    parameters = task["parameters"]
    return {
        "radius_mm": parameters["radius_mm"],
        "youngs_modulus_mpa": task["material"]["youngs_modulus_mpa"],
        "poisson_ratio": task["material"]["poisson_ratio"],
        "pressure_mpa": task["load"]["pressure_mpa"],
        "fixed_end_dofs": list(task["constraints"].get("fixed_end", [])),
        "assumptions": list(task.get("assumptions", [])),
    }


def cae_task_from_draft(draft: dict[str, Any], task_id: str, kind: str,
                        text: str) -> CAETaskSpec:
    if not isinstance(draft, dict):
        _fail("validation_error", "CAE extraction draft must be an object")
    allowed = {
        "radius_mm", "youngs_modulus_mpa", "poisson_ratio", "pressure_mpa",
        "fixed_end_dofs", "assumptions",
    }
    unknown = sorted(set(draft) - allowed)
    if unknown:
        _fail("validation_error", f"Unknown CAE draft fields: {unknown}")
    missing = sorted(allowed - set(draft))
    if missing:
        _fail("validation_error", f"Missing CAE draft fields: {missing}")
    if kind not in {"plate", "symmetric", "external"}:
        _fail("unsupported_task", f"Unsupported CAE task kind: {kind}")
    assumptions = list(draft["assumptions"])

    radius = 4.0 if draft["radius_mm"] is None else _finite(
        draft["radius_mm"], "radius_mm", positive=True,
    )
    if draft["radius_mm"] is None:
        assumptions.append("radius_mm uses the frozen single-hole default 4 mm")
    length, width, thickness = 40.0, 24.0, 6.0
    centers = [[12.0, 12.0], [28.0, 12.0]] if kind == "symmetric" else []

    young = 210000.0 if draft["youngs_modulus_mpa"] is None else _finite(
        draft["youngs_modulus_mpa"], "youngs_modulus_mpa", positive=True,
    )
    poisson = 0.3 if draft["poisson_ratio"] is None else _finite(
        draft["poisson_ratio"], "poisson_ratio",
    )
    pressure = 10.0 if draft["pressure_mpa"] is None else _finite(
        draft["pressure_mpa"], "pressure_mpa", positive=True,
    )
    if draft["youngs_modulus_mpa"] is None:
        assumptions.append("youngs_modulus_mpa uses the frozen steel default 210000 MPa")
    if draft["poisson_ratio"] is None:
        assumptions.append("poisson_ratio uses the frozen steel default 0.3")
    if draft["pressure_mpa"] is None:
        assumptions.append("pressure_mpa uses the frozen default 10 MPa")

    dofs = draft["fixed_end_dofs"]
    if dofs == []:
        constraints = {}
    elif dofs == [1, 2, 3]:
        constraints = {"fixed_end": [1, 2, 3]}
    else:
        _fail("unsupported_constraint", f"Unsupported fixed-end DOFs: {dofs}")

    targets = (["end_mean_ux_mm", "left_annulus_sigma_xx_mpa",
                "right_annulus_sigma_xx_mpa"] if kind == "symmetric" else
               ["end_mean_ux_mm", "annulus_mean_sigma_xx_mpa"])
    mesh_match = re.search(r"(?:全局)?网格尺寸\s*([0-9]+(?:\.[0-9]+)?)\s*mm", text)
    mesh_size = float(mesh_match.group(1)) if mesh_match else 1.8
    max_match = re.search(r"(?:上限|最多|不超过)\s*([0-9]+)\s*个四面体", text)
    max_tetrahedra = (int(max_match.group(1)) if max_match else
                      16000 if kind == "symmetric" else 12000)
    if not mesh_match:
        assumptions.append("global_size_mm uses the frozen default 1.8 mm")
    if not max_match:
        assumptions.append(f"max_tetrahedra uses the frozen default {max_tetrahedra}")

    parameters = {
        "radius_mm": radius, "length_mm": length, "width_mm": width,
        "thickness_mm": thickness,
        "frame": {"rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                  "translation": [0, 0, 0]},
    }
    if kind == "symmetric":
        parameters["hole_centers"] = centers
    return CAETaskSpec(
        task_id=task_id,
        kind=kind,
        template_version="symmetric-plate-v1" if kind == "symmetric" else "perforated-plate-v6",
        parameters=parameters,
        units="N-mm-MPa",
        physics="linear_elasticity",
        material={"youngs_modulus_mpa": young, "poisson_ratio": poisson},
        load={"type": "uniform_axial_traction", "pressure_mpa": pressure,
              "policy": "constant_pressure", "region": "load_end"},
        constraints=constraints,
        targets=targets,
        mesh={"element": "C3D4", "global_size_mm": mesh_size,
              "max_tetrahedra": max_tetrahedra},
        sources=["natural_language"],
        assumptions=assumptions,
    )


def _number(text: str, pattern: str, label: str, missing: list[str], default=None):
    match = re.search(pattern, text, re.IGNORECASE)
    if match:
        return float(match.group(1))
    if default is not None:
        return default
    missing.append(label)
    return None


def _detect_cae_kind(text: str) -> str:
    lowered = text.lower()
    if "双孔" in text or "两孔" in text or "double-hole" in lowered:
        return "symmetric"
    if "外部" in text and "step" in lowered:
        return "external"
    if "单孔" in text or "带孔" in text or "孔径" in text or "single-hole" in lowered:
        return "plate"
    raise TaskClarificationError(["geometry"], "Could not identify exactly one supported geometry")


def parse_cae_natural_language(text: str, task_id: str | None = None) -> CAETaskSpec:
    if not isinstance(text, str) or not text.strip():
        _fail("validation_error", "Natural-language CAE task must be nonempty")
    if "GPa" in text and "MPa" in text:
        _fail("unit_mismatch", "The request mixes GPa and MPa in one task")
    kind = _detect_cae_kind(text)

    missing: list[str] = []
    assumptions: list[str] = []
    radius = _number(text, r"(?:孔径|两孔半径|孔半径|半径)(?:改成|改为|设为|设置为)?\s*([0-9]+(?:\.[0-9]+)?)\s*mm", "radius_mm", missing)
    young = _number(text, r"弹性模量\s*([0-9]+(?:\.[0-9]+)?)\s*MPa", "youngs_modulus_mpa", missing, 210000.0)
    poisson = _number(text, r"泊松比\s*([0-9]+(?:\.[0-9]+)?)", "poisson_ratio", missing, 0.3)
    pressure = _number(text, r"(?:拉应力|压力|载荷)[^0-9]{0,12}([0-9]+(?:\.[0-9]+)?)\s*MPa", "pressure_mpa", missing, 10.0)
    mesh_size = _number(text, r"(?:全局)?网格尺寸\s*([0-9]+(?:\.[0-9]+)?)\s*mm", "global_size_mm", missing, 1.8)
    if young == 210000.0 and "弹性模量" not in text:
        assumptions.append("youngs_modulus_mpa uses the frozen steel default 210000 MPa")
    if poisson == 0.3 and "泊松比" not in text:
        assumptions.append("poisson_ratio uses the frozen steel default 0.3")
    if pressure == 10.0 and "MPa" not in text:
        assumptions.append("pressure_mpa uses the frozen default 10 MPa")
    if mesh_size == 1.8 and "网格尺寸" not in text:
        assumptions.append("global_size_mm uses the frozen default 1.8 mm")

    max_match = re.search(r"(?:上限|最多|不超过)\s*([0-9]+)\s*个四面体", text)
    max_tetrahedra = int(max_match.group(1)) if max_match else (16000 if kind == "symmetric" else 12000)
    if re.search(r"没有(?:给出任何)?约束|无约束", text):
        constraints = {}
    elif re.search(r"右端(?:面)?固定|右端固支", text):
        constraints = {"fixed_end": [1, 2, 3]}
    else:
        constraints = {"fixed_end": [1, 2, 3]}
        assumptions.append("fixed_end uses the frozen three-DOF support default")

    if kind == "symmetric":
        targets = ["end_mean_ux_mm", "left_annulus_sigma_xx_mpa", "right_annulus_sigma_xx_mpa"]
        parameters = {
            "radius_mm": radius, "length_mm": 40.0, "width_mm": 24.0, "thickness_mm": 6.0,
            "frame": {"rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "translation": [0, 0, 0]},
            "hole_centers": [[12.0, 12.0], [28.0, 12.0]],
        }
    else:
        targets = ["end_mean_ux_mm"]
        if "孔边" in text or "环带" in text:
            targets.append("annulus_mean_sigma_xx_mpa")
        parameters = {
            "radius_mm": radius, "length_mm": 40.0, "width_mm": 24.0, "thickness_mm": 6.0,
            "frame": {"rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "translation": [0, 0, 0]},
        }
    if not constraints:
        _fail("underconstrained", "At least one physical constraint is required")
    if missing:
        raise TaskClarificationError(missing, "CAE task has missing required numeric fields")
    if task_id is None:
        task_id = "cae-" + sha256(text.encode("utf-8")).hexdigest()[:10]
    return CAETaskSpec(
        task_id=task_id,
        kind=kind,
        template_version="symmetric-plate-v1" if kind == "symmetric" else "perforated-plate-v6",
        parameters=parameters,
        units="N-mm-MPa",
        physics="linear_elasticity",
        material={"youngs_modulus_mpa": young, "poisson_ratio": poisson},
        load={"type": "uniform_axial_traction", "pressure_mpa": pressure,
              "policy": "constant_pressure", "region": "load_end"},
        constraints=constraints,
        targets=targets,
        mesh={"element": "C3D4", "global_size_mm": mesh_size, "max_tetrahedra": max_tetrahedra},
        sources=["natural_language"],
        assumptions=assumptions,
    )


def extract_cae_task(text: str, task_id: str | None = None,
                     model: ModelClient | None = None,
                     protocol: str = "flat") -> CAETaskSpec:
    if model is None:
        return parse_cae_natural_language(text, task_id)
    if protocol not in {"nested", "flat_raw", "flat"}:
        raise ValueError(f"Unknown extraction protocol: {protocol}")
    resolved_task_id = task_id or "cae-" + sha256(text.encode("utf-8")).hexdigest()[:10]
    kind = _detect_cae_kind(text)

    if protocol == "nested":
        schema = cae_task_schema()
        prompt = (
            "Extract a complete nested CAE analysis task from the request. Return only JSON matching "
            "the schema. Include geometry kind, dimensions, frame, hole centers, targets, mesh, "
            "material, load, constraints, and sources. Do not solve the task. Do not omit fields or "
            "use null; deterministic code will not fill defaults in this protocol.\n"
            f"Use task_id exactly {resolved_task_id!r}.\n"
            f"Schema: {json.dumps(schema, ensure_ascii=False)}\nRequest: {text}"
        )
        response = model.complete(prompt, schema)
        try:
            task = CAETaskSpec.from_dict(response)
        except CAETaskError as error:
            if error.error.code in {
                "missing_semantic_region", "underconstrained", "empty_solver_set",
                "unit_mismatch", "ambiguous_region", "ambiguous_constraint", "load_conflict",
            }:
                raise
            raise ModelOutputError(f"Model returned an invalid nested CAE task: {error}") from error
        except MeshAgentError as error:
            raise ModelOutputError(f"Model returned an invalid nested CAE task: {error}") from error
        if task.task_id != resolved_task_id:
            _fail("model_output_error", f"Model changed task_id to {task.task_id}")
        return task

    if protocol == "flat_raw":
        schema = cae_raw_flat_schema()
        example = {
            "task_id": "example-only", "kind": "plate",
            "template_version": "perforated-plate-v6", "radius_mm": 5.0,
            "dimensions_mm": [40.0, 24.0, 6.0], "hole_centers_mm": [],
            "frame_rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "frame_translation": [0, 0, 0],
            "youngs_modulus_mpa": 210000.0, "poisson_ratio": 0.3, "pressure_mpa": 10.0,
            "fixed_end_dofs": [1, 2, 3],
            "targets": ["end_mean_ux_mm", "annulus_mean_sigma_xx_mpa"],
            "global_size_mm": 1.8, "max_tetrahedra": 12000, "assumptions": [],
        }
        prompt = (
            "Extract a complete flat CAE task from the request. Return only JSON matching the schema. "
            "Every field is required; do not use null and do not omit geometry, targets, mesh, or "
            "frame. Deterministic code only assembles the task and does not fill defaults.\n"
            f"Use task_id exactly {resolved_task_id!r}.\n"
            f"Example for a different request: {json.dumps(example, ensure_ascii=False)}\n"
            f"Schema: {json.dumps(schema, ensure_ascii=False)}\nRequest: {text}"
        )
        response = model.complete(prompt, schema)
        try:
            return cae_task_from_raw_draft(response, resolved_task_id)
        except CAETaskError as error:
            if error.error.code in {
                "missing_semantic_region", "underconstrained", "empty_solver_set",
                "unit_mismatch", "ambiguous_region", "ambiguous_constraint", "load_conflict",
            }:
                raise
            raise ModelOutputError(f"Model returned an invalid raw flat CAE task: {error}") from error
        except MeshAgentError as error:
            raise ModelOutputError(f"Model returned an invalid raw flat CAE task: {error}") from error

    schema = cae_extraction_schema()
    example = {
        "radius_mm": 5.0, "youngs_modulus_mpa": 210000.0, "poisson_ratio": 0.3,
        "pressure_mpa": 10.0, "fixed_end_dofs": [1, 2, 3], "assumptions": [],
    }
    prompt = (
        "Extract only radius, material, pressure, and constraint fields from the CAE request. "
        "Return only JSON matching the schema. Do not solve the task. Geometry kind, task ID, frozen "
        "dimensions, frame, hole centers, targets, mesh settings, template version, units, physics, "
        "load type, and sources are supplied by deterministic code. Use null for omitted numeric "
        "fields so frozen defaults can be applied. fixed_end_dofs is [1,2,3] when the right end is "
        "fixed and [] only when the request explicitly says there are no constraints.\n"
        f"The deterministic geometry kind for this request is {kind!r}.\n"
        f"Example for a different request: {json.dumps(example, ensure_ascii=False)}\n"
        f"Schema: {json.dumps(schema, ensure_ascii=False)}\nRequest: {text}"
    )
    response = model.complete(prompt, schema)
    try:
        if "template_version" in response and "parameters" in response:
            task = CAETaskSpec.from_dict(response)
            if task.task_id != resolved_task_id:
                _fail("model_output_error", f"Model changed task_id to {task.task_id}")
            return task
        task = cae_task_from_draft(response, resolved_task_id, kind, text)
    except CAETaskError as error:
        if error.error.code in {
            "missing_semantic_region", "underconstrained", "empty_solver_set",
            "unit_mismatch", "ambiguous_region", "ambiguous_constraint", "load_conflict",
        }:
            raise
        raise ModelOutputError(f"Model returned an invalid CAE task: {error}") from error
    except MeshAgentError as error:
        raise ModelOutputError(f"Model returned an invalid CAE task: {error}") from error
    return task


def clarification_request(missing_info: list[str] | tuple[str, ...], *,
                          candidates: dict[str, Any] | None = None) -> dict[str, Any]:
    if not missing_info and not candidates:
        _fail("validation_error", "Clarification request requires missing fields or candidates")
    return {
        "status": "requires_human",
        "missing_info": list(missing_info),
        "candidates": candidates or {},
        "automatic": False,
    }


def resolve_clarification(request: dict[str, Any], answers: dict[str, Any]) -> dict[str, Any]:
    if request.get("status") != "requires_human":
        _fail("validation_error", "Clarification is not pending")
    if not isinstance(answers, dict) or not answers:
        _fail("validation_error", "At least one clarification answer is required")
    resolved = dict(request)
    resolved["status"] = "resolved"
    resolved["answers"] = answers
    return resolved
