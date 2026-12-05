"""Uniform-versus-adaptive Poisson mesh experiments."""

import json
from pathlib import Path
import resource

from ..planar_mesher import export_candidate
from ..runtime.files import atomic_write_json
from .adaptive import adaptive_solve, uniform_solve
from .poisson import load_mesh


def _matched_comparison(adaptive_records, uniform_records):
    comparisons = []
    for adaptive in adaptive_records:
        uniform = min(uniform_records, key=lambda record: abs(record["dofs"] - adaptive["dofs"]))
        comparisons.append({
            "adaptive_level": adaptive["level"],
            "adaptive_dofs": adaptive["dofs"],
            "uniform_level": uniform["level"],
            "uniform_dofs": uniform["dofs"],
            "adaptive_l2_error": adaptive["l2_error"],
            "uniform_l2_error": uniform["l2_error"],
            "l2_error_ratio": adaptive["l2_error"] / uniform["l2_error"],
            "adaptive_h1_error": adaptive["h1_error"],
            "uniform_h1_error": uniform["h1_error"],
            "h1_error_ratio": adaptive["h1_error"] / uniform["h1_error"],
        })
    return comparisons


def run_case(case: str, output_dir: Path, *, global_size_mm: float = 5.0):
    output_dir.mkdir(parents=True)
    mesh_path = output_dir / "mesh.msh"
    export_candidate(case, mesh_path, sizing=(None, None), global_size_mm=global_size_mm)
    mesh = load_mesh(mesh_path)
    adaptive = adaptive_solve(mesh, max_levels=3)
    uniform = uniform_solve(mesh, levels=2)
    result = {
        "case": case,
        "mesh_file": mesh_path.name,
        "adaptive": adaptive["records"],
        "uniform": uniform["records"],
        "matched_comparison": _matched_comparison(adaptive["records"], uniform["records"]),
        "boundary_mapping_preserved": all(
            record["boundary_condition_max_error"] < 1e-12 for record in adaptive["records"]
        ),
        "peak_rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "linear_elasticity": "NOT RUN",
        "cfd": "NOT RUN",
    }
    atomic_write_json(output_dir / "result.json", result)
    return result


def run_suite(output_root: Path, cases=("rectangle", "l-shape")):
    output_root.mkdir(parents=True)
    results = {case: run_case(case, output_root / case) for case in cases}
    summary = {
        "scope": "Phase 6 Poisson manufactured-solution benchmark",
        "status": "completed",
        "cases": results,
        "conclusion": "Adaptive and uniform refinement are compared at nearest DOF budgets; no physical accuracy claim is made from shape quality alone.",
        "linear_elasticity": "NOT RUN",
        "cfd": "NOT RUN",
    }
    atomic_write_json(output_root / "summary.json", summary)
    return summary
