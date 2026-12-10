"""Three-dimensional stress-recovery indicators for Phase 11 WP2."""

import math

import numpy as np

from .static_milestone import require


def element_stress_tensor(stress_by_element, tetrahedra):
    require(set(stress_by_element) == set(range(1, len(tetrahedra) + 1)),
            "Stress table does not cover every tetrahedron")
    stress = np.array([
        np.mean(np.asarray(stress_by_element[index + 1], dtype=float), axis=0)
        for index in range(len(tetrahedra))
    ])
    require(stress.shape == (len(tetrahedra), 6), "Expected six stress components per tetrahedron")
    require(np.all(np.isfinite(stress)), "Stress table contains nonfinite values")
    return stress


def stress_recovery_indicator(points, tetrahedra, determinant, stress):
    """Return cell indicators and a volume-weighted stress-recovery summary."""
    points = np.asarray(points, dtype=float)
    tetrahedra = np.asarray(tetrahedra, dtype=int)
    determinant = np.asarray(determinant, dtype=float)
    stress = np.asarray(stress, dtype=float)
    require(points.ndim == 2 and points.shape[1] == 3, "Expected points with shape (nodes, 3)")
    require(tetrahedra.ndim == 2 and tetrahedra.shape[1] == 4,
            "Expected tetrahedra with shape (cells, 4)")
    require(len(tetrahedra) > 0 and tetrahedra.min() >= 0 and tetrahedra.max() < len(points),
            "Tetrahedron connectivity is empty or out of range")
    require(determinant.shape == (len(tetrahedra),) and stress.shape == (len(tetrahedra), 6),
            "Determinant and stress arrays must match the tetrahedron count")
    require(np.all(np.isfinite(determinant) & (determinant > 0)),
            "Stress recovery requires positive finite tetrahedron determinants")
    require(np.all(np.isfinite(stress)), "Stress recovery received nonfinite stress")

    volumes = determinant / 6.0
    flat_nodes = tetrahedra.ravel()
    nodal_volume = np.zeros(len(points), dtype=float)
    np.add.at(nodal_volume, flat_nodes, np.repeat(volumes, 4))
    require(np.all(nodal_volume[tetrahedra] > 0), "Stress recovery found nodes without volume")

    nodal_stress = np.zeros((len(points), 6), dtype=float)
    for component in range(6):
        np.add.at(
            nodal_stress[:, component], flat_nodes,
            np.repeat(stress[:, component] * volumes, 4),
        )
    recovered_nodes = nodal_stress / nodal_volume[:, None]
    recovered_stress = recovered_nodes[tetrahedra].mean(axis=1)
    difference = stress - recovered_stress
    indicator_squared = volumes * np.sum(difference**2, axis=1)

    global_indicator = float(np.sqrt(indicator_squared.sum()))
    recovered_energy = float(np.sqrt(np.sum(volumes[:, None] * recovered_stress**2)))
    relative_indicator = global_indicator / recovered_energy if recovered_energy > 0 else 0.0
    if global_indicator > 0:
        marked_count = max(1, math.ceil(0.30 * len(indicator_squared)))
        marked = np.zeros(len(indicator_squared), dtype=bool)
        marked[np.argsort(indicator_squared, kind="stable")[-marked_count:]] = True
        marked_fraction = float(marked.mean())
    else:
        marked_fraction = 0.0
    summary = {
        "global_indicator": global_indicator,
        "relative_indicator": float(relative_indicator),
        "max_cell_indicator": float(np.sqrt(indicator_squared.max())),
        "marked_fraction_top_30pct": marked_fraction,
        "recovered_stress_energy": recovered_energy,
    }
    return np.sqrt(indicator_squared), summary


def _stress_matrices(stress):
    stress = np.asarray(stress, dtype=float)
    matrices = np.zeros((len(stress), 3, 3), dtype=float)
    matrices[:, 0, 0] = stress[:, 0]
    matrices[:, 1, 1] = stress[:, 1]
    matrices[:, 2, 2] = stress[:, 2]
    matrices[:, 0, 1] = matrices[:, 1, 0] = stress[:, 3]
    matrices[:, 0, 2] = matrices[:, 2, 0] = stress[:, 4]
    matrices[:, 1, 2] = matrices[:, 2, 1] = stress[:, 5]
    return matrices


def _traction_jump_indicator_reference(points, tetrahedra, stress):
    """Original loop implementation, kept for equivalence validation."""
    points = np.asarray(points, dtype=float)
    tetrahedra = np.asarray(tetrahedra, dtype=int)
    stress = np.asarray(stress, dtype=float)
    require(points.ndim == 2 and points.shape[1] == 3, "Expected points with shape (nodes, 3)")
    require(tetrahedra.ndim == 2 and tetrahedra.shape[1] == 4,
            "Expected tetrahedra with shape (cells, 4)")
    require(len(tetrahedra) > 0 and tetrahedra.min() >= 0 and tetrahedra.max() < len(points),
            "Tetrahedron connectivity is empty or out of range")
    require(stress.shape == (len(tetrahedra), 6), "Stress arrays must match tetrahedron count")
    require(np.all(np.isfinite(stress)), "Traction-jump indicator received nonfinite stress")

    faces = {}
    for cell, tetrahedron in enumerate(tetrahedra):
        for opposite in range(4):
            nodes = np.delete(tetrahedron, opposite)
            triangle = points[nodes]
            normal = np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])
            twice_area = float(np.linalg.norm(normal))
            require(math.isfinite(twice_area) and twice_area > 0,
                    "Traction-jump indicator found a degenerate face")
            faces.setdefault(tuple(sorted(map(int, nodes))), []).append(
                (cell, normal / twice_area, twice_area / 2.0),
            )

    matrices = _stress_matrices(stress)
    indicator_squared = np.zeros(len(tetrahedra), dtype=float)
    interior_faces = 0
    for entries in faces.values():
        require(len(entries) <= 2, "Traction-jump indicator found a nonmanifold face")
        if len(entries) != 2:
            continue
        first, second = entries
        cell_a, normal, area = first
        cell_b = second[0]
        jump = (matrices[cell_a] - matrices[cell_b]) @ normal
        contribution = 0.5 * math.sqrt(area) * area * float(jump @ jump)
        indicator_squared[cell_a] += contribution
        indicator_squared[cell_b] += contribution
        interior_faces += 1

    global_indicator = float(np.sqrt(indicator_squared.sum()))
    if global_indicator > 0:
        marked_count = max(1, math.ceil(0.30 * len(indicator_squared)))
        marked = np.zeros(len(indicator_squared), dtype=bool)
        marked[np.argsort(indicator_squared, kind="stable")[-marked_count:]] = True
        marked_fraction = float(marked.mean())
    else:
        marked_fraction = 0.0
    summary = {
        "global_indicator": global_indicator,
        "max_cell_indicator": float(np.sqrt(indicator_squared.max())),
        "marked_fraction_top_30pct": marked_fraction,
        "interior_face_count": int(interior_faces),
    }
    return np.sqrt(indicator_squared), summary


def traction_jump_indicator(points, tetrahedra, stress):
    """Vectorized cell indicators from inter-element normal-traction jumps.

    Numerically equivalent to _traction_jump_indicator_reference (validated
    to roundoff); face assembly via sorted node triples instead of per-face
    Python dict loops.
    """
    points = np.asarray(points, dtype=float)
    tetrahedra = np.asarray(tetrahedra, dtype=int)
    stress = np.asarray(stress, dtype=float)
    require(points.ndim == 2 and points.shape[1] == 3, "Expected points with shape (nodes, 3)")
    require(tetrahedra.ndim == 2 and tetrahedra.shape[1] == 4,
            "Expected tetrahedra with shape (cells, 4)")
    require(len(tetrahedra) > 0 and tetrahedra.min() >= 0 and tetrahedra.max() < len(points),
            "Tetrahedron connectivity is empty or out of range")
    require(stress.shape == (len(tetrahedra), 6), "Stress arrays must match tetrahedron count")
    require(np.all(np.isfinite(stress)), "Traction-jump indicator received nonfinite stress")

    n_cells = len(tetrahedra)
    instances = []
    owners = []
    for opposite in range(4):
        instances.append(np.sort(np.delete(tetrahedra, opposite, axis=1), axis=1))
        owners.append(np.arange(n_cells))
    instances = np.concatenate(instances)
    owners = np.concatenate(owners)
    unique_faces, inverse, counts = np.unique(
        instances, axis=0, return_inverse=True, return_counts=True
    )
    require(int(counts.max(initial=0)) <= 2, "Traction-jump indicator found a nonmanifold face")
    triangles = points[unique_faces]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    twice_areas = np.linalg.norm(normals, axis=1)
    require(np.all(np.isfinite(twice_areas) & (twice_areas > 0)),
            "Traction-jump indicator found a degenerate face")
    unit_normals = normals / twice_areas[:, None]
    areas = twice_areas / 2.0

    order = np.argsort(inverse, kind="stable")
    sorted_inverse = inverse[order]
    sorted_owners = owners[order]
    interior_starts = np.flatnonzero(counts == 2)
    offsets = np.concatenate(([0], np.cumsum(counts)))
    first = offsets[interior_starts]
    cell_a = sorted_owners[first]
    cell_b = sorted_owners[first + 1]
    matrices = _stress_matrices(stress)
    jump = np.einsum("fij,fj->fi", matrices[cell_a] - matrices[cell_b],
                     unit_normals[interior_starts])
    contributions = 0.5 * np.sqrt(areas[interior_starts]) * areas[interior_starts] \
        * np.einsum("fi,fi->f", jump, jump)
    indicator_squared = np.zeros(n_cells, dtype=float)
    np.add.at(indicator_squared, cell_a, contributions)
    np.add.at(indicator_squared, cell_b, contributions)

    global_indicator = float(np.sqrt(indicator_squared.sum()))
    if global_indicator > 0:
        marked_count = max(1, math.ceil(0.30 * len(indicator_squared)))
        marked = np.zeros(len(indicator_squared), dtype=bool)
        marked[np.argsort(indicator_squared, kind="stable")[-marked_count:]] = True
        marked_fraction = float(marked.mean())
    else:
        marked_fraction = 0.0
    summary = {
        "global_indicator": global_indicator,
        "max_cell_indicator": float(np.sqrt(indicator_squared.max())),
        "marked_fraction_top_30pct": marked_fraction,
        "interior_face_count": int(len(interior_starts)),
    }
    return np.sqrt(indicator_squared), summary


def combined_stress_residual_indicator(points, tetrahedra, determinant, stress):
    """Combine normalized stress-recovery and traction-jump indicators."""
    stress_indicator, stress_summary = stress_recovery_indicator(
        points, tetrahedra, determinant, stress,
    )
    residual_indicator, residual_summary = traction_jump_indicator(points, tetrahedra, stress)
    positive_stress = stress_indicator[stress_indicator > 0]
    positive_residual = residual_indicator[residual_indicator > 0]
    stress_reference = float(np.median(positive_stress)) if len(positive_stress) else 1.0
    residual_reference = float(np.median(positive_residual)) if len(positive_residual) else 1.0
    combined = np.sqrt(
        (stress_indicator / stress_reference)**2 + (residual_indicator / residual_reference)**2,
    )
    summary = {
        "stress_recovery": stress_summary,
        "traction_jump": residual_summary,
        "stress_normalization": stress_reference,
        "residual_normalization": residual_reference,
        "global_indicator": float(np.sqrt(np.sum(combined**2))),
        "max_cell_indicator": float(combined.max()),
    }
    return combined, summary
