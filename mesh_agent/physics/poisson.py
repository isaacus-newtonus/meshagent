"""Two-dimensional Poisson solver, exact errors, and residual indicators."""

from dataclasses import dataclass
import math
from pathlib import Path
import time

import meshio
import numpy as np
from skfem import Basis, BilinearForm, ElementTriP1, LinearForm, asm, condense, solve
from skfem.io.meshio import from_meshio


@dataclass(frozen=True)
class ManufacturedSolution:
    lx: float = 40.0
    ly: float = 24.0

    @property
    def eigenvalue(self):
        return (math.pi / self.lx) ** 2 + (math.pi / self.ly) ** 2

    def exact_xy(self, x, y):
        return np.sin(math.pi * np.asarray(x) / self.lx) * np.sin(math.pi * np.asarray(y) / self.ly)

    def source_xy(self, x, y):
        return self.eigenvalue * self.exact_xy(x, y)

    def gradient_xy(self, x, y):
        x = np.asarray(x)
        y = np.asarray(y)
        gx = (math.pi / self.lx) * np.cos(math.pi * x / self.lx) * np.sin(math.pi * y / self.ly)
        gy = (math.pi / self.ly) * np.sin(math.pi * x / self.lx) * np.cos(math.pi * y / self.ly)
        return np.stack((gx, gy), axis=0)


def load_mesh(path: Path):
    meshio_mesh = meshio.gmsh.read(path)
    return from_meshio(meshio_mesh)


def element_gradients(mesh, coefficients):
    points = mesh.p[:, mesh.t]
    x0, y0 = points[:, 0, :]
    x1, y1 = points[:, 1, :]
    x2, y2 = points[:, 2, :]
    double_area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    u0, u1, u2 = coefficients[mesh.t]
    gx = ((y1 - y2) * u0 + (y2 - y0) * u1 + (y0 - y1) * u2) / double_area
    gy = ((x2 - x1) * u0 + (x0 - x2) * u1 + (x1 - x0) * u2) / double_area
    return np.stack((gx, gy), axis=0)


def solve_poisson(mesh, solution: ManufacturedSolution):
    basis = Basis(mesh, ElementTriP1())

    @BilinearForm
    def stiffness(u, v, w):
        from skfem.helpers import dot
        return dot(u.grad, v.grad)

    @LinearForm
    def load(v, w):
        return v * solution.source_xy(w.x[0], w.x[1])

    matrix = asm(stiffness, basis)
    rhs = asm(load, basis)
    boundary_dofs = basis.get_dofs(mesh.boundary_facets()).all()
    boundary_values = solution.exact_xy(basis.doflocs[0, boundary_dofs], basis.doflocs[1, boundary_dofs])
    prescribed = np.zeros(basis.N)
    prescribed[boundary_dofs] = boundary_values
    condensed_matrix, condensed_rhs, interior_values, interior_dofs = condense(
        matrix, rhs, D=boundary_dofs, x=prescribed,
    )
    coefficients = np.zeros(basis.N)
    coefficients[interior_dofs] = solve(condensed_matrix, condensed_rhs)
    coefficients[boundary_dofs] = boundary_values
    return basis, coefficients


def exact_errors(basis, coefficients, solution: ManufacturedSolution):
    coordinates = basis.global_coordinates()
    numerical = basis.interpolate(coefficients)
    exact = solution.exact_xy(coordinates[0], coordinates[1])
    l2 = float(np.sqrt(np.sum(basis.dx * (numerical - exact) ** 2)))
    numerical_gradient = element_gradients(basis.mesh, coefficients)
    exact_gradient = solution.gradient_xy(coordinates[0], coordinates[1])
    difference = numerical_gradient[:, :, None] - exact_gradient
    h1 = float(np.sqrt(np.sum(basis.dx * np.sum(difference ** 2, axis=0))))
    return {"l2_error": l2, "h1_error": h1}


def triangle_areas(mesh):
    points = mesh.p[:, mesh.t]
    first = points[:, 1, :] - points[:, 0, :]
    second = points[:, 2, :] - points[:, 0, :]
    return np.abs(first[0] * second[1] - first[1] * second[0]) / 2.0


def residual_indicators(basis, coefficients, solution: ManufacturedSolution):
    mesh = basis.mesh
    vertices = mesh.p[:, mesh.t]
    centroids = vertices.mean(axis=1)
    areas = triangle_areas(mesh)
    source = solution.source_xy(centroids[0], centroids[1])
    indicators = areas ** 2 * source ** 2
    gradients = element_gradients(mesh, coefficients)
    interior = mesh.f2t[1] >= 0
    for facet in np.flatnonzero(interior):
        first, second = mesh.f2t[:, facet]
        nodes = mesh.facets[:, facet]
        edge = mesh.p[:, nodes[1]] - mesh.p[:, nodes[0]]
        length = float(np.linalg.norm(edge))
        normal = np.array([edge[1], -edge[0]]) / length
        jump = float(np.dot(gradients[:, first] - gradients[:, second], normal))
        contribution = 0.5 * length ** 2 * jump ** 2
        indicators[first] += contribution
        indicators[second] += contribution
    return indicators


def solve_and_measure(path: Path, solution: ManufacturedSolution | None = None):
    solution = solution or ManufacturedSolution()
    mesh = load_mesh(path)
    started = time.perf_counter()
    basis, coefficients = solve_poisson(mesh, solution)
    solve_s = time.perf_counter() - started
    errors = exact_errors(basis, coefficients, solution)
    indicators = residual_indicators(basis, coefficients, solution)
    return {
        "mesh_file": str(path),
        "dofs": int(basis.N),
        "triangles": int(mesh.nelements),
        "solve_time_s": solve_s,
        **errors,
        "estimator": float(np.sqrt(np.sum(indicators))),
        "indicators": indicators,
        "mesh": mesh,
        "basis": basis,
        "coefficients": coefficients,
    }


def target_size_field(mesh, indicators, reference_size: float | None = None):
    indicators = np.maximum(np.asarray(indicators, dtype=float), 1e-30)
    areas = triangle_areas(mesh)
    h0 = reference_size or float(np.median(np.sqrt(areas)))
    mean_indicator = float(indicators.mean())
    target = h0 * (indicators / mean_indicator) ** -0.5
    return np.clip(target, 0.4 * h0, 1.5 * h0)


def marked_elements(indicators, fraction: float = 0.30):
    indicators = np.asarray(indicators)
    threshold = float(np.quantile(indicators, 1.0 - fraction))
    return np.flatnonzero(indicators >= threshold)
