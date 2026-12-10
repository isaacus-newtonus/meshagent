"""Dual-weighted residual (DWR) prototype machinery for Phase 11.

The dual problem is solved independently of the primal: the adjoint load is
the derivative of the target functional (end-face mean axial displacement,
the WP1 target) with respect to the displacement degrees of freedom. For this
self-adjoint benchmark family the end-mean functional is proportional to the
primal traction load, so the discrete dual solution is proportional to the
primal solution; the pilot verifies that proportionality numerically instead
of copying the primal vector. A secondary mid-slice functional (genuinely
different adjoint on the bar) is included as a diagnostic that the solver
machinery is independent.

Error weights use a uniformly refined P1 dual solve: w = z_refined - I_h z on
faces, combined with primal traction jumps (element residuals vanish for P1
tetrahedra under zero body force).
"""

import math

import numpy as np
import skfem
from skfem import Basis, ElementTetP1, ElementVector, FacetBasis, asm, condense, solve
from skfem.models.elasticity import lame_parameters, linear_elasticity

from .static_milestone import (
    E,
    LENGTH,
    NU,
    THICKNESS,
    TRACTION,
    WIDTH,
    require,
    unit_axial_load,
)

PLANE_TOL_MM = 1e-7
PLANES = {
    "fixed_end": (0, 0.0),
    "load_end": (0, LENGTH),
    "y_min": (1, 0.0),
    "y_max": (1, WIDTH),
    "z_min": (2, 0.0),
    "z_max": (2, THICKNESS),
}
BAR_FIXED_COMPONENTS = {
    "fixed_end": ("u^1",),
    "y_min": ("u^2",),
    "z_min": ("u^3",),
}
PLATE_FIXED_COMPONENTS = {"fixed_end": ("u^1", "u^2", "u^3")}
COMPONENT_INDEX = {"u^1": 0, "u^2": 1, "u^3": 2}


def plane_facet_ids(mesh, axis, coordinate):
    """Facet ids whose three nodes all lie on the given coordinate plane."""
    facets = np.asarray(mesh.facets)
    points = np.asarray(mesh.p)
    on_plane = np.abs(points[axis, facets] - coordinate) <= PLANE_TOL_MM
    return np.flatnonzero(np.all(on_plane, axis=0))


def bar_planes(mesh):
    return {
        "load_end": plane_facet_ids(mesh, 0, LENGTH),
        "fixed_end": plane_facet_ids(mesh, 0, 0.0),
        "y_min": plane_facet_ids(mesh, 1, 0.0),
        "z_min": plane_facet_ids(mesh, 2, 0.0),
    }


def plate_planes(mesh):
    return {
        "load_end": plane_facet_ids(mesh, 0, LENGTH),
        "fixed_end": plane_facet_ids(mesh, 0, 0.0),
    }


def assemble_problem(mesh, planes, fixed_components):
    """Assemble stiffness/load with the same forms as elastic_solve."""
    element = ElementVector(ElementTetP1())
    basis = Basis(mesh, element)
    load_basis = FacetBasis(mesh, element, facets=planes["load_end"])
    area_weights = asm(unit_axial_load, load_basis)
    load = TRACTION * area_weights
    require(math.isclose(float(load.sum()), TRACTION * WIDTH * THICKNESS, rel_tol=1e-7),
            "Incorrect assembled axial force")
    fixed_parts = []
    for plane, components in fixed_components.items():
        nodal = basis.get_dofs(planes[plane]).nodal
        for component in components:
            fixed_parts.append(nodal[component])
    fixed = np.unique(np.concatenate(fixed_parts))
    lam, mu = lame_parameters(E, NU)
    stiffness = asm(linear_elasticity(lam, mu), basis)
    return {
        "basis": basis,
        "stiffness": stiffness,
        "load": load,
        "area_weights": area_weights,
        "fixed": fixed,
        "lam": lam,
        "mu": mu,
    }


def _solve_condensed(stiffness, rhs, fixed):
    solution = solve(*condense(stiffness, rhs, D=fixed))
    require(np.all(np.isfinite(solution)), "Nonfinite solution")
    return solution


def _free_residual_inf(stiffness, vector, rhs, fixed):
    residual = stiffness @ vector - rhs
    mask = np.ones(len(vector), dtype=bool)
    mask[fixed] = False
    return float(np.max(np.abs(residual[mask]))) if np.any(mask) else 0.0


def _midplane_weights(mesh, basis):
    """Derivative of a mid-slice mean-ux functional (bar diagnostic target)."""
    tetra = np.asarray(mesh.t)
    points = np.asarray(mesh.p)
    volumes = tetra_volumes(points.T, tetra.T)
    centroids = points[:, tetra].mean(axis=1).T
    in_slice = np.abs(centroids[:, 0] - LENGTH / 2) <= 2.5
    weights = np.zeros(basis.N)
    ux_dofs = basis.nodal_dofs[0]
    for cell in np.flatnonzero(in_slice):
        contribution = volumes[cell] / 4.0
        for node in tetra[:, cell]:
            weights[ux_dofs[node]] += contribution
    total = weights.sum()
    require(total > 0, "Mid-slice weights are empty")
    return weights / total


def solve_problem(mesh, planes, fixed_components, *, midplane_diagnostic=False,
                  dual_only=False):
    """Primal and independent dual solves on one mesh (dual_only skips primal)."""
    assembled = assemble_problem(mesh, planes, fixed_components)
    stiffness, load, fixed = assembled["stiffness"], assembled["load"], assembled["fixed"]
    area_weights = assembled["area_weights"]
    displacement = None if dual_only else _solve_condensed(stiffness, load, fixed)

    end_weights = area_weights / area_weights.sum()
    dual_end = _solve_condensed(stiffness, end_weights, fixed)

    result = {
        "displacement": displacement,
        "dual_end": dual_end,
        "end_weights": end_weights,
        "basis": assembled["basis"],
        "fixed": fixed,
        "lam": assembled["lam"],
        "mu": assembled["mu"],
        "load_sum": float(load.sum()),
        "end_mean_ux_mm": float(end_weights @ displacement) if displacement is not None else None,
        "dual_free_residual_rel": float(
            _free_residual_inf(stiffness, dual_end, end_weights, fixed)
            / float(np.max(np.abs(end_weights)))
        ),
    }
    if displacement is not None:
        result.update({
            "primal_free_residual_rel": float(
                _free_residual_inf(stiffness, displacement, load, fixed) / load.sum()
            ),
            "dual_proportionality_rel": float(
                np.linalg.norm(dual_end - displacement / (TRACTION * float(area_weights.sum())))
                / np.linalg.norm(dual_end)
            ),
        })
    if midplane_diagnostic:
        mid_weights = _midplane_weights(mesh, assembled["basis"])
        dual_mid = _solve_condensed(stiffness, mid_weights, fixed)
        result.update({
            "dual_mid": dual_mid,
            "mid_weights": mid_weights,
            "dual_mid_free_residual_rel": float(
                _free_residual_inf(stiffness, dual_mid, mid_weights, fixed)
                / float(np.max(np.abs(mid_weights)))
            ),
            "dual_mid_cosine_with_primal": float(
                dual_mid @ displacement
                / (np.linalg.norm(dual_mid) * np.linalg.norm(displacement))
            ),
        })
    return result


def solve_bar_dual(mesh, planes):
    return solve_problem(mesh, planes, BAR_FIXED_COMPONENTS, midplane_diagnostic=True)


def solve_plate_dual(mesh, planes):
    return solve_problem(mesh, planes, PLATE_FIXED_COMPONENTS)


def tetra_volumes(points, tetrahedra):
    points = np.asarray(points, dtype=float)
    tetrahedra = np.asarray(tetrahedra)
    vertices = points[tetrahedra]
    jacobian = (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1)
    return np.abs(np.linalg.det(jacobian)) / 6.0


def element_gradients(basis, displacement):
    gradient = basis.interpolate(displacement).grad[..., 0]  # (3, 3, cells)
    return np.asarray(gradient, dtype=float).transpose(2, 0, 1)  # (cells, 3, 3)


def element_stresses(basis, displacement, lam, mu):
    gradient = element_gradients(basis, displacement)
    strain = 0.5 * (gradient + gradient.transpose(0, 2, 1))
    trace = np.trace(strain, axis1=1, axis2=2)
    stress = lam * trace[:, None, None] * np.eye(3)[None] + 2 * mu * strain
    voigt = np.column_stack([
        stress[:, 0, 0], stress[:, 1, 1], stress[:, 2, 2],
        stress[:, 0, 1], stress[:, 0, 2], stress[:, 1, 2],
    ])
    return voigt, strain


def _face_adjacency(mesh):
    tetra = np.asarray(mesh.t)  # (4, cells)
    faces = {}
    for cell in range(tetra.shape[1]):
        nodes = tetra[:, cell]
        for opposite in range(4):
            face = tuple(sorted(int(n) for n in np.delete(nodes, opposite)))
            faces.setdefault(face, []).append(cell)
    return faces


def _locate_elements(mesh, points):
    """Locate points (npoints, dim) by nearest element centroid.

    Deliberately avoids skfem's element_finder, whose dense search allocates
    O(npoints x nelements) memory. Face-midpoint quadrature points lie on
    shared facets where P1 interpolation is independent of the adjacent
    element chosen; curved-boundary points extrapolate linearly.
    """
    from scipy.spatial import cKDTree

    points = np.asarray(points, dtype=float)
    tetra = np.asarray(mesh.t)
    mesh_points = np.asarray(mesh.p, dtype=float)
    centroids = mesh_points[:, tetra].mean(axis=1).T
    tree = cKDTree(centroids)
    _, located = tree.query(points)
    return np.asarray(located, dtype=int)


def _probe_values(basis, vector, points):
    """Evaluate a P1 vector field at points (dim, npoints); returns (npoints, dim).

    Barycentric interpolation in the located element; points marginally
    outside a curved facet extrapolate linearly from the nearest element.
    """
    points = np.asarray(points, dtype=float).T  # (npoints, dim)
    mesh = basis.mesh
    tetra = np.asarray(mesh.t)
    mesh_points = np.asarray(mesh.p, dtype=float)
    nodal_values = np.asarray(vector, dtype=float)[basis.nodal_dofs].T  # (nodes, dim)
    located = _locate_elements(mesh, points)
    values = np.empty((len(points), 3))
    chunk = 8192
    for start in range(0, len(points), chunk):
        stop = min(start + chunk, len(points))
        cells = located[start:stop]
        vertices = mesh_points.T[tetra.T[cells]]  # (chunk, 4, 3)
        matrix = (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1)
        rhs = (points[start:stop] - vertices[:, 0])[:, :, None]
        barycentric_rest = np.linalg.solve(matrix, rhs)[:, :, 0]
        barycentric = np.column_stack([
            1.0 - barycentric_rest.sum(axis=1), barycentric_rest
        ])
        values[start:stop] = np.einsum(
            "ci,cid->cd", barycentric, nodal_values[tetra.T[cells]]
        )
    return values


def _boundary_mask(centroid, fixed_components):
    mask = np.ones(3)
    for plane, components in fixed_components.items():
        axis, coordinate = PLANES[plane]
        if abs(centroid[axis] - coordinate) <= PLANE_TOL_MM:
            for component in components:
                mask[COMPONENT_INDEX[component]] = 0.0
    return mask


def dwr_indicators(mesh, basis, displacement, dual_coarse, refined, lam, mu,
                   fixed_components):
    """Element DWR contributions from face jumps against refined-dual weights."""
    stress_voigt, _ = element_stresses(basis, displacement, lam, mu)
    matrices = np.zeros((len(stress_voigt), 3, 3))
    matrices[:, 0, 0] = stress_voigt[:, 0]
    matrices[:, 1, 1] = stress_voigt[:, 1]
    matrices[:, 2, 2] = stress_voigt[:, 2]
    matrices[:, 0, 1] = matrices[:, 1, 0] = stress_voigt[:, 3]
    matrices[:, 0, 2] = matrices[:, 2, 0] = stress_voigt[:, 4]
    matrices[:, 1, 2] = matrices[:, 2, 1] = stress_voigt[:, 5]

    refined_basis = refined["basis"]
    faces = _face_adjacency(mesh)
    points = np.asarray(mesh.p)
    tetra = np.asarray(mesh.t)
    centroids = points[:, tetra].mean(axis=1).T

    quad_points = []
    face_records = []
    for nodes, cells in faces.items():
        pts = points[:, list(nodes)]
        midpoints = np.column_stack([
            0.5 * (pts[:, 0] + pts[:, 1]),
            0.5 * (pts[:, 1] + pts[:, 2]),
            0.5 * (pts[:, 2] + pts[:, 0]),
        ])
        normal = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
        twice_area = float(np.linalg.norm(normal))
        require(twice_area > 0, "Degenerate face in DWR assembly")
        normal = normal / twice_area
        area = twice_area / 2.0
        start = len(quad_points)
        quad_points.extend(midpoints.T)
        face_records.append((nodes, cells, normal, area, start))

    quad_array = np.asarray(quad_points).T  # (3, nquad)
    weights_refined = _probe_values(refined_basis, refined["dual_end"], quad_array)
    weights_coarse = _probe_values(basis, dual_coarse, quad_array)
    dual_weights = weights_refined - weights_coarse  # (nquad, 3)

    eta = np.zeros(len(stress_voigt))
    for nodes, cells, normal, area, start in face_records:
        w = dual_weights[start:start + 3]
        weights_q = area / 3.0
        if len(cells) == 2:
            cell_a, cell_b = cells
            direction = centroids[cell_b] - centroids[cell_a]
            if float(direction @ normal) < 0:
                normal = -normal
                cell_a, cell_b = cell_b, cell_a
            jump = (matrices[cell_a] - matrices[cell_b]) @ normal
            contribution = weights_q * float(np.sum(w @ jump))
            eta[cell_a] += 0.5 * contribution
            eta[cell_b] += 0.5 * contribution
        elif len(cells) == 1:
            cell = cells[0]
            centroid_face = points[:, list(nodes)].mean(axis=1)
            outward = normal
            if float((centroid_face - centroids[cell]) @ outward) < 0:
                outward = -outward
            residual = -matrices[cell] @ outward
            if abs(centroid_face[0] - LENGTH) <= PLANE_TOL_MM:
                residual = residual + np.array([TRACTION, 0.0, 0.0])
            mask = _boundary_mask(centroid_face, fixed_components)
            contribution = weights_q * float(np.sum((w * mask) @ residual))
            eta[cell] += contribution
        else:
            require(False, "Nonmanifold face in DWR assembly")
    return eta, float(eta.sum())


def refined_dual(mesh, planes, fixed_components):
    refined_mesh = mesh.refined()
    refined_planes = {
        "load_end": plane_facet_ids(refined_mesh, 0, LENGTH),
        "fixed_end": plane_facet_ids(refined_mesh, 0, 0.0),
        "y_min": plane_facet_ids(refined_mesh, 1, 0.0),
        "z_min": plane_facet_ids(refined_mesh, 2, 0.0),
    }
    result = solve_problem(
        refined_mesh, refined_planes, fixed_components, dual_only=True,
    )
    result["mesh"] = refined_mesh
    result["planes"] = refined_planes
    return result


def analytic_end_ux():
    return TRACTION * LENGTH / E


def true_energy_errors_analytic(mesh, basis, displacement, lam, mu):
    """Per-element energy error against the exact uniaxial bar solution."""
    _, strain = element_stresses(basis, displacement, lam, mu)
    axial = TRACTION / E
    exact_strain = np.diag([axial, -NU * axial, -NU * axial])
    delta = strain - exact_strain[None]
    trace = np.trace(delta, axis1=1, axis2=2)
    density = 0.5 * (lam * trace**2 + 2 * mu * np.sum(delta * delta, axis=(1, 2)))
    volumes = tetra_volumes(np.asarray(mesh.p).T, np.asarray(mesh.t).T)
    return volumes * density


def true_energy_errors_reference(mesh, basis, displacement, reference, lam, mu):
    """Per-element energy error against a reference-mesh solution."""
    _, strain = element_stresses(basis, displacement, lam, mu)
    ref_mesh, ref_basis, ref_displacement = reference
    _, ref_strain = element_stresses(ref_basis, ref_displacement, lam, mu)
    points = np.asarray(mesh.p)
    tetra = np.asarray(mesh.t)
    centroids = points[:, tetra].mean(axis=1).T
    located = _locate_elements(ref_mesh, centroids)
    delta = strain - ref_strain[located]
    trace = np.trace(delta, axis1=1, axis2=2)
    density = 0.5 * (lam * trace**2 + 2 * mu * np.sum(delta * delta, axis=(1, 2)))
    volumes = tetra_volumes(points.T, tetra.T)
    return volumes * density


def spearman_correlation(first, second):
    first = np.asarray(first, dtype=float)
    second = np.asarray(second, dtype=float)
    require(len(first) == len(second) and len(first) > 2, "Spearman inputs must align")

    def ranks(values):
        order = np.argsort(values, kind="stable")
        result = np.empty(len(values), dtype=float)
        result[order] = np.arange(len(values), dtype=float)
        sorted_values = values[order]
        index = 0
        while index < len(values):
            end = index
            while end + 1 < len(values) and sorted_values[end + 1] == sorted_values[index]:
                end += 1
            if end > index:
                result[order[index:end + 1]] = 0.5 * (index + end)
            index = end + 1
        return result

    rank_x, rank_y = ranks(first), ranks(second)
    if np.std(rank_x) == 0 or np.std(rank_y) == 0:
        return 0.0
    return float(np.corrcoef(rank_x, rank_y)[0, 1])
