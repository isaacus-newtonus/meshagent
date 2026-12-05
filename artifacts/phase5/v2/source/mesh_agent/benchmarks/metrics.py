"""Phase 4 aggregate metrics, repeatability, and parameter-response checks."""

from collections import Counter, defaultdict
import math

import numpy as np

from .baselines import BaselineResult
from .catalog import BenchmarkCatalog


def _stats(values):
    numbers = [float(value) for value in values if value is not None and math.isfinite(float(value))]
    if not numbers:
        return {"mean": None, "std": None, "min": None, "max": None}
    return {"mean": float(np.mean(numbers)), "std": float(np.std(numbers)),
            "min": float(np.min(numbers)), "max": float(np.max(numbers))}


def _metric_summary(results: list[BaselineResult]):
    candidates = [result.best_candidate for result in results if result.best_candidate]
    return {
        "min_shape_quality": _stats([candidate["metrics"].get("min_shape_quality") for candidate in candidates]),
        "shape_quality_p05": _stats([candidate["metrics"].get("shape_quality_p05") for candidate in candidates]),
        "low_quality_fraction": _stats([candidate["metrics"].get("low_shape_quality_fraction") for candidate in candidates]),
        "triangles": _stats([candidate["metrics"].get("triangles") for candidate in candidates]),
        "analytic_area_error_mm2": _stats([candidate["metrics"].get("analytic_area_error_mm2") for candidate in candidates]),
    }


def summarize_results(results: list[BaselineResult], catalog: BenchmarkCatalog):
    task_lookup = {task.task_id: task for task in catalog.tasks}
    grouped = defaultdict(list)
    for result in results:
        grouped[result.baseline].append(result)
    summary = {}
    for baseline, baseline_results in sorted(grouped.items()):
        failures = Counter(result.failure_type for result in baseline_results if result.status != "passed")
        by_split = {}
        for split in ("train", "validation", "test"):
            subset = [result for result in baseline_results if task_lookup[result.task_id].split == split]
            if subset:
                by_split[split] = {"tasks": len(subset),
                                   "success_rate": sum(result.status == "passed" for result in subset) / len(subset),
                                   "metrics": _metric_summary(subset)}
        by_difficulty = {}
        for difficulty in ("easy", "tight", "medium", "hard"):
            subset = [result for result in baseline_results if task_lookup[result.task_id].difficulty == difficulty]
            if subset:
                by_difficulty[difficulty] = {"tasks": len(subset),
                                             "success_rate": sum(result.status == "passed" for result in subset) / len(subset)}
        summary[baseline] = {
            "runs": len(baseline_results),
            "success_rate": sum(result.status == "passed" for result in baseline_results) / len(baseline_results),
            "metrics": _metric_summary(baseline_results),
            "generations": _stats([result.generations for result in baseline_results]),
            "tool_calls": _stats([result.tool_calls for result in baseline_results]),
            "elapsed_s": _stats([result.elapsed_s for result in baseline_results]),
            "cpu_s": _stats([result.cpu_s for result in baseline_results]),
            "model_calls": _stats([result.model_calls for result in baseline_results]),
            "failure_types": dict(failures),
            "by_split": by_split,
            "by_difficulty": by_difficulty,
        }
    return summary


def repeatability(results: list[BaselineResult]):
    grouped = defaultdict(list)
    for result in results:
        grouped[result.baseline, result.task_id].append(result)
    output = {}
    for (baseline, task_id), subset in sorted(grouped.items()):
        output[f"{baseline}:{task_id}"] = {
            "runs": len(subset),
            "success_rate": _stats([1.0 if result.status == "passed" else 0.0 for result in subset]),
            "min_shape_quality": _stats([
                result.best_candidate["metrics"].get("min_shape_quality") for result in subset
                if result.best_candidate
            ]),
            "generations": _stats([result.generations for result in subset]),
            "elapsed_s": _stats([result.elapsed_s for result in subset]),
        }
    return output


def parameter_response(results: list[BaselineResult]):
    records = []
    for result in results:
        for candidate in result.candidates:
            if not candidate.metrics:
                continue
            records.append({
                "global_size_mm": candidate.constraints["global_size_mm"],
                "local_size_mm": candidate.constraints["local_size_mm"],
                "triangles": candidate.metrics.get("triangles"),
                "min_shape_quality": candidate.metrics.get("min_shape_quality"),
            })

    def correlation(first: str, second: str):
        pairs = [(record[first], record[second]) for record in records
                 if record[first] is not None and record[second] is not None]
        if len(pairs) < 3:
            return {"count": len(pairs), "pearson": None}
        x = np.array([pair[0] for pair in pairs], dtype=float)
        y = np.array([pair[1] for pair in pairs], dtype=float)
        if np.std(x) < 1e-12 or np.std(y) < 1e-12:
            return {"count": len(pairs), "pearson": None}
        return {"count": len(pairs), "pearson": float(np.corrcoef(x, y)[0, 1])}

    return {
        "global_size_vs_triangles": correlation("global_size_mm", "triangles"),
        "local_size_vs_min_shape_quality": correlation("local_size_mm", "min_shape_quality"),
        "candidate_count": len(records),
    }
