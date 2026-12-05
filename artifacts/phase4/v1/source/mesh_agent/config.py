"""Shared mesh task format for the CLI and JSON files."""

from dataclasses import dataclass, fields
import json
import math
from pathlib import Path


@dataclass(frozen=True)
class MeshSettings:
    unit: str = "mm"
    global_size_mm: float = 3.5
    local_size_mm: float = 1.0
    transition_distance_mm: float = 5.0
    max_tetrahedra: int = 30_000
    low_quality_sicn_threshold: float = 0.2
    max_low_quality_fraction: float = 0.01

    def __post_init__(self):
        if self.unit != "mm":
            raise ValueError('unit must be "mm"')

        for name in ("global_size_mm", "local_size_mm", "transition_distance_mm"):
            value = getattr(self, name)
            try:
                valid = type(value) in (int, float) and math.isfinite(value) and value > 0
            except OverflowError:
                valid = False
            if not valid:
                raise ValueError(f"{name} must be a finite positive number")
        if self.local_size_mm >= self.global_size_mm:
            raise ValueError("local_size_mm must be smaller than global_size_mm")
        if type(self.max_tetrahedra) is not int or self.max_tetrahedra <= 0:
            raise ValueError("max_tetrahedra must be a positive integer")

        for name in ("low_quality_sicn_threshold", "max_low_quality_fraction"):
            value = getattr(self, name)
            if type(value) not in (int, float) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be a number between 0 and 1")


@dataclass(frozen=True)
class MeshTask:
    input_step: Path
    refined_surface_tags: tuple[int, ...]
    settings: MeshSettings

    def __post_init__(self):
        tags = self.refined_surface_tags
        if not tags or any(type(tag) is not int or tag <= 0 for tag in tags):
            raise ValueError("refined_surface_tags must contain at least one positive integer surface tag")
        object.__setattr__(self, "refined_surface_tags", tuple(sorted(set(tags))))


def unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate field {key!r}")
        result[key] = value
    return result


def load_task(path):
    """Read a flat JSON task and resolve the STEP path from the task file's directory."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_json_object)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        input_step = data.pop("input_step", None)
        if not isinstance(input_step, str) or not input_step.strip():
            raise ValueError("input_step must be a nonempty file path")
        tags = data.pop("refined_surface_tags", None)
        if not isinstance(tags, list):
            raise ValueError("refined_surface_tags must be an array of confirmed surface tags")
        unknown = data.keys() - {field.name for field in fields(MeshSettings)}
        if unknown:
            raise ValueError(f"Unknown task fields {sorted(unknown)}")

        return MeshTask(path.parent / input_step, tuple(tags), MeshSettings(**data))
    except (OSError, ValueError) as error:
        raise ValueError(f"Invalid task file {path}: {error}") from error
