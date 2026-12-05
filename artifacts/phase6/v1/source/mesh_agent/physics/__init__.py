"""Physics-aware mesh evaluation and adaptive refinement."""

from .adaptive import adaptive_solve, uniform_solve
from .experiment import run_case, run_suite
from .poisson import (
    ManufacturedSolution,
    exact_errors,
    load_mesh,
    marked_elements,
    residual_indicators,
    solve_and_measure,
    solve_poisson,
    target_size_field,
)

__all__ = [
    "ManufacturedSolution",
    "adaptive_solve",
    "exact_errors",
    "load_mesh",
    "marked_elements",
    "residual_indicators",
    "run_case",
    "run_suite",
    "solve_and_measure",
    "solve_poisson",
    "target_size_field",
    "uniform_solve",
]
