"""Error-driven adaptive refinement for two-dimensional Poisson problems."""

import numpy as np
import time

from .poisson import (
    ManufacturedSolution,
    exact_errors,
    marked_elements,
    residual_indicators,
    solve_poisson,
    target_size_field,
    triangle_areas,
)


def adaptive_solve(mesh, solution: ManufacturedSolution | None = None, *, max_levels: int = 3,
                   refine_fraction: float = 0.30):
    solution = solution or ManufacturedSolution()
    records = []
    current = mesh
    for level in range(max_levels):
        started = time.perf_counter()
        basis, coefficients = solve_poisson(current, solution)
        solve_time_s = time.perf_counter() - started
        errors = exact_errors(basis, coefficients, solution)
        indicators = residual_indicators(basis, coefficients, solution)
        target_sizes = target_size_field(current, indicators)
        marked = marked_elements(indicators, refine_fraction)
        boundary_dofs = basis.get_dofs(current.boundary_facets()).all()
        boundary_values = solution.exact_xy(basis.doflocs[0, boundary_dofs], basis.doflocs[1, boundary_dofs])
        boundary_error = float(np.max(np.abs(coefficients[boundary_dofs] - boundary_values)))
        records.append({
            "level": level,
            "dofs": int(basis.N),
            "triangles": int(current.nelements),
            "solve_time_s": solve_time_s,
            **errors,
            "estimator": float(np.sqrt(np.sum(indicators))),
            "marked_elements": int(len(marked)),
            "target_size_min_mm": float(target_sizes.min()),
            "target_size_mean_mm": float(target_sizes.mean()),
            "target_size_max_mm": float(target_sizes.max()),
            "boundary_condition_max_error": boundary_error,
            "area_mm2": float(triangle_areas(current).sum()),
        })
        if level + 1 >= max_levels:
            break
        current = current.refined(marked)
    return {"records": records, "mesh": current}


def uniform_solve(mesh, solution: ManufacturedSolution | None = None, *, levels: int = 2):
    solution = solution or ManufacturedSolution()
    records = []
    current = mesh
    for level in range(levels + 1):
        started = time.perf_counter()
        basis, coefficients = solve_poisson(current, solution)
        solve_time_s = time.perf_counter() - started
        errors = exact_errors(basis, coefficients, solution)
        indicators = residual_indicators(basis, coefficients, solution)
        records.append({
            "level": level,
            "dofs": int(basis.N),
            "triangles": int(current.nelements),
            "solve_time_s": solve_time_s,
            **errors,
            "estimator": float(np.sqrt(np.sum(indicators))),
            "area_mm2": float(triangle_areas(current).sum()),
        })
        if level < levels:
            current = current.refined()
    return {"records": records, "mesh": current}
