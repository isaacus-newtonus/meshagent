"""Frozen Phase 4 benchmark task catalog and leakage checks."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json

from ..schemas import MeshConstraints, MeshTaskSpec


@dataclass(frozen=True)
class BenchmarkTask:
    task_id: str
    case: str
    refine: str | None
    split: str
    difficulty: str
    max_triangles: int
    min_shape_quality: float

    def __post_init__(self):
        if self.split not in {"train", "validation", "test"}:
            raise ValueError("split must be train, validation, or test")
        if self.difficulty not in {"easy", "medium", "tight", "hard"}:
            raise ValueError("invalid difficulty")
        MeshTaskSpec(self.task_id, self.case, self.refine,
                     MeshConstraints(max_triangles=self.max_triangles,
                                     min_shape_quality=self.min_shape_quality))

    def to_task(self) -> MeshTaskSpec:
        return MeshTaskSpec(
            self.task_id,
            self.case,
            self.refine,
            MeshConstraints(max_triangles=self.max_triangles,
                            min_shape_quality=self.min_shape_quality),
            source_text=f"benchmark:{self.task_id}",
        )

    def to_dict(self):
        return asdict(self)


BENCHMARK_TASKS = (
    BenchmarkTask("rectangle-easy", "rectangle", None, "train", "easy", 250, 0.10),
    BenchmarkTask("rectangle-tight", "rectangle", None, "train", "tight", 150, 0.12),
    BenchmarkTask("single-hole-easy", "single-hole", None, "train", "easy", 800, 0.10),
    BenchmarkTask("single-hole-tight", "single-hole", None, "train", "tight", 400, 0.12),
    BenchmarkTask("double-hole-left", "double-hole", "left", "validation", "medium", 700, 0.10),
    BenchmarkTask("double-hole-right", "double-hole", "right", "validation", "medium", 700, 0.10),
    BenchmarkTask("l-shape-notch", "l-shape", None, "test", "medium", 250, 0.10),
    BenchmarkTask("narrow-gap", "narrow-gap", None, "test", "hard", 700, 0.10),
)


class BenchmarkCatalog:
    def __init__(self, tasks=BENCHMARK_TASKS):
        self.tasks = tuple(tasks)
        ids = [task.task_id for task in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("Benchmark task IDs must be unique")

    def by_split(self, split: str):
        return tuple(task for task in self.tasks if task.split == split)

    def leakage_check(self) -> dict:
        families = {}
        for task in self.tasks:
            families.setdefault(task.case, set()).add(task.split)
        leaked = {family: sorted(splits) for family, splits in families.items() if len(splits) > 1}
        return {"passed": not leaked, "leaked_families": leaked,
                "family_splits": {family: sorted(splits) for family, splits in families.items()}}

    def config_hash(self) -> str:
        payload = json.dumps([task.to_dict() for task in self.tasks], sort_keys=True,
                             separators=(",", ":"), ensure_ascii=True)
        return sha256(payload.encode("utf-8")).hexdigest()

    def to_dict(self):
        return {"version": "v1.0", "config_sha256": self.config_hash(),
                "leakage_check": self.leakage_check(),
                "tasks": [task.to_dict() for task in self.tasks]}
