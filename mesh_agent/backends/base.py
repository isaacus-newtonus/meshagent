"""Transport-independent meshing backend capability contract."""

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
import math
from pathlib import Path
from typing import Any

from ..errors import ValidationError


@dataclass(frozen=True)
class BackendCapabilities:
    name: str
    version: str
    dimensions: tuple[int, ...]
    geometry_inputs: tuple[str, ...]
    cell_types: tuple[str, ...]
    supports_local_refinement: bool
    supports_physical_groups: bool
    supports_repair: bool
    quality_metrics: tuple[str, ...]
    msh_version: str

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class MeshRequest:
    geometry_kind: str
    output_path: Path
    geometry_path: Path | None = None
    box_dimensions: tuple[float, float, float] | None = None
    global_size_mm: float = 3.5
    local_size_mm: float = 1.0
    transition_distance_mm: float = 5.0
    refined_surface_tags: tuple[int, ...] = ()
    max_elements: int = 30_000
    seed: int = 1

    def __post_init__(self):
        if self.geometry_kind not in {"step", "box"}:
            raise ValidationError("geometry_kind must be step or box")
        for name in ("global_size_mm", "local_size_mm", "transition_distance_mm"):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValidationError(f"{name} must be finite and positive")
        if self.local_size_mm >= self.global_size_mm:
            raise ValidationError("local_size_mm must be smaller than global_size_mm")
        if type(self.max_elements) is not int or self.max_elements <= 0:
            raise ValidationError("max_elements must be a positive integer")
        if self.geometry_kind == "step" and (self.geometry_path is None or not Path(self.geometry_path).is_file()):
            raise ValidationError("step requests require an existing geometry_path")
        if self.geometry_kind == "box":
            if self.box_dimensions is None or len(self.box_dimensions) != 3:
                raise ValidationError("box requests require three dimensions")
            if any(type(value) not in (int, float) or not math.isfinite(value) or value <= 0
                   for value in self.box_dimensions):
                raise ValidationError("box dimensions must be finite and positive")

    def to_dict(self):
        return {
            "geometry_kind": self.geometry_kind,
            "output_path": str(self.output_path),
            "geometry_path": str(self.geometry_path) if self.geometry_path else None,
            "box_dimensions": list(self.box_dimensions) if self.box_dimensions else None,
            "global_size_mm": self.global_size_mm,
            "local_size_mm": self.local_size_mm,
            "transition_distance_mm": self.transition_distance_mm,
            "refined_surface_tags": list(self.refined_surface_tags),
            "max_elements": self.max_elements,
            "seed": self.seed,
        }


@dataclass
class MeshResult:
    status: str
    backend: str
    mesh_path: str | None
    metrics: dict[str, Any] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    cost: dict[str, Any] = field(default_factory=dict)
    capabilities: dict[str, Any] = field(default_factory=dict)
    attempts: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


class MeshingBackend(ABC):
    capabilities: BackendCapabilities

    def supports(self, request: MeshRequest) -> bool:
        return (request.geometry_kind in self.capabilities.geometry_inputs
                and "tetra" in self.capabilities.cell_types)

    @abstractmethod
    def mesh(self, request: MeshRequest) -> MeshResult:
        raise NotImplementedError
