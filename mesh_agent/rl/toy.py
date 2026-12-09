"""Deterministic toy mesh tasks for fast reinforcement-learning development."""

from copy import deepcopy
from hashlib import sha256
import json
import math

from ..benchmarks.catalog import BenchmarkTask
from ..schemas import GeometrySpec


TOY_TASKS = (
    BenchmarkTask("toy-rectangle", "rectangle", None, "train", "easy", 150, 0.75),
    BenchmarkTask("toy-single-hole", "single-hole", None, "train", "medium", 400, 0.78),
    BenchmarkTask("toy-double-hole", "double-hole", "left", "validation", "medium", 700, 0.78),
    BenchmarkTask("toy-narrow-gap", "narrow-gap", None, "test", "hard", 700, 0.80),
)

_IDEAL_LOCAL_SIZE_MM = {
    "rectangle": 1.00,
    "single-hole": 0.90,
    "double-hole": 0.90,
    "l-shape": 0.55,
    "narrow-gap": 0.24,
}


class ToyMeshEvaluator:
    """Predict mesh metrics from parameters without invoking Gmsh.

    The model is intentionally deterministic and inexpensive. It preserves the
    evaluator contract used by ``MeshMeshEnv`` so experiments can later switch to
    ``CachedSkillEvaluator`` without changing the environment or policy code.
    """

    def __init__(self):
        self.cache = {}
        self.evaluations = 0
        self.cache_hits = 0

    @staticmethod
    def _key(task: BenchmarkTask, constraints: dict) -> str:
        payload = json.dumps(
            {
                "task": task.task_id,
                "global_size_mm": constraints["global_size_mm"],
                "local_size_mm": constraints["local_size_mm"],
                "algorithm": constraints["algorithm"],
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return sha256(payload.encode("utf-8")).hexdigest()

    @staticmethod
    def _metrics(task: BenchmarkTask, constraints: dict) -> dict:
        geometry = GeometrySpec.from_case(task.case)
        features = geometry.features
        global_size = float(constraints["global_size_mm"])
        local_size = float(constraints["local_size_mm"])
        ideal_local = _IDEAL_LOCAL_SIZE_MM[task.case]

        global_score = math.exp(-((global_size - 4.0) / 0.90) ** 2)
        local_score = math.exp(-((local_size - ideal_local) / max(0.08, ideal_local * 0.60)) ** 2)
        algorithm_score = 1.0 if constraints["algorithm"] == "frontal-delaunay" else 0.90
        min_quality = max(0.0, min(1.0, global_score * local_score * algorithm_score))

        feature_factor = (
            1.0
            + 2.0 * float(features["hole_count"])
            + 3.0 * float(features["has_concave_corner"])
            + 8.0 * float(features["has_narrow_gap"])
        )
        local_factor = max(0.90, min(1.40, 0.90 + 0.20 * ideal_local / local_size))
        algorithm_factor = 1.0 if constraints["algorithm"] == "frontal-delaunay" else 0.95
        triangles = round(
            geometry.analytic_area_mm2 / global_size**2 * feature_factor * local_factor * algorithm_factor
        )
        return {
            "min_shape_quality": min_quality,
            "shape_quality_p05": min(1.0, min_quality + 0.05),
            "low_shape_quality_fraction": max(0.0, 0.70 - min_quality) * 0.20,
            "triangles": triangles,
            "analytic_area_error_mm2": 0.0,
        }

    def evaluate(self, task: BenchmarkTask, constraints: dict) -> dict:
        key = self._key(task, constraints)
        if key in self.cache:
            self.cache_hits += 1
            return {**deepcopy(self.cache[key]), "cache_hit": True, "actual_cost_s": 0.0}

        metrics = self._metrics(task, constraints)
        failures = []
        if metrics["triangles"] > task.max_triangles:
            failures.append(f"Triangle count {metrics['triangles']} exceeds {task.max_triangles}")
        if metrics["min_shape_quality"] < task.min_shape_quality:
            failures.append(
                f"Minimum shape quality {metrics['min_shape_quality']:.3f} "
                f"is below {task.min_shape_quality:.3f}"
            )
        result = {
            "status": "passed" if not failures else "failed",
            "metrics": metrics,
            "failures": failures,
            "model": "toy-mesh-v1",
        }
        self.cache[key] = deepcopy(result)
        self.evaluations += 1
        return {**result, "cache_hit": False, "actual_cost_s": 0.0}
