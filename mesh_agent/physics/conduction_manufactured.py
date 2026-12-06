"""Manufactured steady-conduction solution with uniform body flux."""

import math

import numpy as np
from skfem import Basis, BilinearForm, ElementTetP1, LinearForm, asm, condense, solve
from skfem.helpers import dot

from .conduction import CONDUCTIVITY
from .static_milestone import LENGTH, THICKNESS, WIDTH, require

BODY_FLUX = 0.00002


def _xyz(points):
    points = np.asarray(points, dtype=float)
    if points.shape[0] == 3:
        return points[0], points[1], points[2]
    require(points.ndim == 2 and points.shape[1] == 3, "Expected points with shape (3, ...) or (n, 3)")
    return points[:, 0], points[:, 1], points[:, 2]


def exact_temperature(points):
    x, y, z = _xyz(points)
    return 20.0 + 0.1 * x - 0.05 * y + 0.02 * z - BODY_FLUX / (6.0 * CONDUCTIVITY) * (
        x**2 + y**2 + z**2
    )


def exact_gradient(points):
    x, y, z = _xyz(points)
    factor = BODY_FLUX / (3.0 * CONDUCTIVITY)
    return np.array([0.1 - factor * x, -0.05 - factor * y, 0.02 - factor * z])


def exact_heat_flux(points):
    return -CONDUCTIVITY * exact_gradient(points)


def solve_manufactured(mesh):
    require(math.isfinite(BODY_FLUX) and BODY_FLUX > 0, "Body flux must be positive")

    @BilinearForm
    def stiffness(u, v, w):
        return CONDUCTIVITY * dot(u.grad, v.grad)

    @LinearForm
    def source(v, w):
        return v * BODY_FLUX

    basis = Basis(mesh, ElementTetP1())
    matrix = asm(stiffness, basis)
    load = asm(source, basis)
    boundary_dofs = basis.get_dofs(mesh.boundary_facets()).all()
    prescribed = exact_temperature(basis.doflocs[:, boundary_dofs].T)
    condensed_matrix, condensed_rhs, _, interior_dofs = condense(
        matrix, load, D=boundary_dofs, x=prescribed,
    )
    coefficients = np.zeros(basis.N)
    coefficients[interior_dofs] = solve(condensed_matrix, condensed_rhs)
    coefficients[boundary_dofs] = prescribed
    require(np.all(np.isfinite(coefficients)), "Manufactured conduction solution is nonfinite")

    quadrature = Basis(mesh, ElementTetP1(), intorder=5)
    coordinates = quadrature.global_coordinates()
    numerical = quadrature.interpolate(coefficients)
    exact = exact_temperature(coordinates)
    l2_error = float(np.sqrt(np.sum(quadrature.dx * (numerical - exact)**2)))
    numerical_gradient = quadrature.interpolate(coefficients).grad
    exact_gradient_values = exact_gradient(coordinates)
    h1_error = float(np.sqrt(np.sum(
        quadrature.dx * np.sum((numerical_gradient - exact_gradient_values)**2, axis=0),
    )))
    numerical_flux = -CONDUCTIVITY * numerical_gradient
    exact_flux = exact_heat_flux(coordinates)
    flux_l2_error = float(np.sqrt(np.sum(
        quadrature.dx * np.sum((numerical_flux - exact_flux)**2, axis=0),
    )))

    residual = matrix @ coefficients - load
    boundary_reaction = float(residual[boundary_dofs].sum())
    total_source = float(BODY_FLUX * np.sum(basis.dx))
    result = {
        "dofs": int(basis.N),
        "temperature_l2_error_k": l2_error,
        "temperature_h1_error_k_per_mm": h1_error,
        "heat_flux_l2_error_w_per_mm2": flux_l2_error,
        "total_source_w": total_source,
        "boundary_reaction_w": boundary_reaction,
        "energy_balance_residual_w": float(boundary_reaction + total_source),
        "temperature_min_k": float(coefficients.min()),
        "temperature_max_k": float(coefficients.max()),
    }
    return basis, coefficients, numerical_flux[:, :, 0].T, result
