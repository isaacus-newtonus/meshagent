"""Independent reread and audit of exported three-dimensional Gmsh meshes."""

from hashlib import file_digest
import math
from pathlib import Path

import meshio
import numpy as np


TETRA_FACES = np.array([[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]])


def _connectivity(block, width: int, point_count: int, label: str, failures: list[str]):
    cells = np.asarray(block.data)
    if cells.ndim != 2 or cells.shape[1] != width or not len(cells):
        failures.append(f"{label} block has invalid shape or is empty")
        return None
    if not np.issubdtype(cells.dtype, np.integer) or np.any(cells < 0) or np.any(cells >= point_count):
        failures.append(f"{label} block has invalid node indices")
        return None
    return cells


def evaluate_step_mesh(path: Path, *, boundary_groups: tuple[str, ...] | None = None) -> dict:
    path = Path(path)
    report = {"status": "failed", "mesh_file": path.name, "failures": []}
    failures = report["failures"]
    try:
        with path.open("rb") as source:
            report["mesh_sha256"] = file_digest(source, "sha256").hexdigest()
        mesh = meshio.gmsh.read(path)
    except Exception as error:
        failures.append(f"Cannot read MSH file: {type(error).__name__}: {error}")
        return report

    points = np.asarray(mesh.points)
    if points.ndim != 2 or points.shape[1] != 3 or not len(points) or not np.isfinite(points).all():
        failures.append("Expected finite three-coordinate mesh points")
        return report
    spans = points.max(axis=0) - points.min(axis=0)
    if not np.isfinite(spans).all() or not np.any(spans > 0):
        failures.append("Mesh has zero or invalid spatial extent")
        return report

    groups = {}
    for name, value in mesh.field_data.items():
        try:
            tag, dimension = int(value[0]), int(value[1])
        except (TypeError, ValueError, IndexError):
            failures.append(f"Invalid physical group definition for {name!r}")
            continue
        groups[name] = (tag, dimension)
    required_boundaries = ("refined_boundary",) if boundary_groups is None else boundary_groups
    required_groups = {"solid": 3, **dict.fromkeys(required_boundaries, 2)}
    for name, dimension in required_groups.items():
        if name not in groups or groups[name][1] != dimension:
            failures.append(f"Missing or invalid physical group {name!r}")
    if boundary_groups is None and "other_boundary" in groups and groups["other_boundary"][1] != 2:
        failures.append("Physical group 'other_boundary' must have dimension 2")

    physical = mesh.cell_data.get("gmsh:physical")
    if physical is None or len(physical) != len(mesh.cells):
        failures.append("Physical tags are missing from one or more cell blocks")
        return report

    tetrahedra = []
    tetra_tags = []
    triangles = []
    triangle_tags = []
    for index, block in enumerate(mesh.cells):
        if not len(block.data):
            continue
        if block.type == "tetra":
            cells = _connectivity(block, 4, len(points), "tetrahedron", failures)
            if cells is not None:
                tetrahedra.append(cells)
                tetra_tags.append(np.asarray(physical[index]))
        elif block.type == "triangle":
            cells = _connectivity(block, 3, len(points), "triangle", failures)
            if cells is not None:
                triangles.append(cells)
                triangle_tags.append(np.asarray(physical[index]))
        elif block.type not in {"line", "vertex"}:
            failures.append(f"Unsupported cell type {block.type!r}")

    if not tetrahedra:
        failures.append("Mesh contains no tetrahedra")
        return report
    tetrahedra = np.concatenate(tetrahedra)
    tetra_tags = np.concatenate(tetra_tags)
    if tetra_tags.shape != (len(tetrahedra),):
        failures.append("Invalid physical tags for tetrahedra")
    elif "solid" in groups and np.any(tetra_tags != groups["solid"][0]):
        failures.append("One or more tetrahedra are outside the solid physical group")

    vertices = points[tetrahedra]
    matrices = np.stack((vertices[:, 1] - vertices[:, 0],
                         vertices[:, 2] - vertices[:, 0],
                         vertices[:, 3] - vertices[:, 0]), axis=2)
    determinants = np.linalg.det(matrices)
    volumes = determinants / 6.0
    finite = np.isfinite(determinants)
    nonpositive = int(np.count_nonzero(~finite | (determinants <= 0)))
    if nonpositive:
        failures.append(f"{nonpositive} tetrahedra have nonpositive or nonfinite Jacobians")

    faces = np.sort(tetrahedra[:, TETRA_FACES].reshape(-1, 3), axis=1)
    unique_faces, face_counts = np.unique(faces, axis=0, return_counts=True)
    invalid_incidence = int(np.count_nonzero(face_counts > 2))
    if invalid_incidence:
        failures.append(f"{invalid_incidence} tetrahedron faces have more than two incident cells")
    exterior = unique_faces[face_counts == 1]

    if triangles:
        triangles = np.concatenate(triangles)
        triangle_tags = np.concatenate(triangle_tags)
        if triangle_tags.shape != (len(triangles),):
            failures.append("Invalid physical tags for triangles")
        allowed_boundaries = (("refined_boundary", "other_boundary")
                              if boundary_groups is None else boundary_groups)
        allowed_tags = {groups[name][0] for name in allowed_boundaries if name in groups}
        if allowed_tags and np.any(~np.isin(triangle_tags, list(allowed_tags))):
            failures.append("One or more boundary triangles have unknown physical tags")
        boundary_faces = np.sort(triangles, axis=1)
        unique_boundary, boundary_counts = np.unique(boundary_faces, axis=0, return_counts=True)
        exterior_set = set(map(tuple, exterior.tolist()))
        boundary_set = set(map(tuple, unique_boundary.tolist()))
        missing = len(exterior_set - boundary_set)
        unexpected = len(boundary_set - exterior_set)
        duplicates = int(np.count_nonzero(boundary_counts > 1))
        if missing:
            failures.append(f"{missing} exterior tetrahedron faces have no boundary triangle")
        if unexpected:
            failures.append(f"{unexpected} boundary triangles are not exterior tetrahedron faces")
        if duplicates:
            failures.append(f"{duplicates} boundary triangles are duplicated")
    else:
        triangle_tags = np.empty(0, dtype=int)
        missing = len(exterior)
        unexpected = 0
        duplicates = 0
        failures.append("Mesh contains no boundary triangles")

    finite_volumes = volumes[finite]
    report["metrics"] = {
        "nodes": len(points),
        "tetrahedra": len(tetrahedra),
        "boundary_triangles": len(triangle_tags),
        "exterior_triangles": len(exterior),
        "missing_boundary_faces": missing,
        "unexpected_boundary_faces": unexpected,
        "duplicate_boundary_faces": duplicates,
        "invalid_face_incidence": invalid_incidence,
        "nonpositive_or_nonfinite_jacobians": nonpositive,
        "min_volume_mm3": float(finite_volumes.min()) if len(finite_volumes) else None,
        "max_volume_mm3": float(finite_volumes.max()) if len(finite_volumes) else None,
        "bounding_box_mm": [points.min(axis=0).tolist(), points.max(axis=0).tolist()],
        "physical_groups": {name: {"tag": tag, "dimension": dimension}
                            for name, (tag, dimension) in groups.items()},
    }
    if not failures:
        report["status"] = "passed"
    return report
