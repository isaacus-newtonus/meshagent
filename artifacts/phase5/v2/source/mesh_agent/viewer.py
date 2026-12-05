"""Create a self-contained browser preview of one or two Gmsh meshes."""

import argparse
import json
from pathlib import Path
import sys

import meshio
import numpy as np


TEMPLATE = Path(__file__).with_name("assets") / "mesh_viewer.html"
SUPPORTED_CELLS = {"vertex", "line", "triangle", "tetra"}
TRIANGLE_EDGES = [[0, 1], [1, 2], [2, 0]]
TETRA_FACES = [[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]]


def read_cells(mesh, cell_type, width):
    cells, groups = [], []
    physical = mesh.cell_data.get("gmsh:physical")
    for index, block in enumerate(mesh.cells):
        if block.type != cell_type or not len(block.data):
            continue
        block_cells = block.data
        if (block_cells.ndim != 2 or block_cells.shape[1] != width
                or not np.issubdtype(block_cells.dtype, np.integer)
                or np.any(block_cells < 0) or np.any(block_cells >= len(mesh.points))):
            raise ValueError(f"Invalid {cell_type} connectivity")
        cells.append(block_cells)
        tags = np.zeros(len(block_cells), dtype=int) if physical is None else np.asarray(physical[index])
        if tags.shape != (len(block_cells),):
            raise ValueError(f"Invalid physical tags for {cell_type} cells")
        groups.append(tags)
    if cells:
        return np.concatenate(cells), np.concatenate(groups)
    return np.empty((0, width), dtype=int), np.empty(0, dtype=int)


def tetra_surface(tetrahedra, triangles, triangle_tags, tetra_tags):
    faces = np.sort(tetrahedra[:, TETRA_FACES].reshape(-1, 3), axis=1)
    unique, first, counts = np.unique(faces, axis=0, return_index=True, return_counts=True)
    exterior = counts == 1
    surface = unique[exterior]
    if not len(surface):
        raise ValueError("The tetrahedra have no exterior triangles to display")

    # Reuse exported surface labels, with volume labels as a fallback for untagged faces.
    tagged_faces = {tuple(face): int(tag) for face, tag in zip(np.sort(triangles, axis=1), triangle_tags) if tag > 0}
    volume_groups = tetra_tags[first[exterior] // len(TETRA_FACES)]
    labels = [
        (2, tagged_faces[tuple(face)]) if tuple(face) in tagged_faces else (3, int(tag))
        for face, tag in zip(surface, volume_groups)
    ]
    return surface, labels


def display_mesh(path):
    if path.suffix.lower() != ".msh":
        raise ValueError("Expected a Gmsh .msh file")
    try:
        mesh = meshio.gmsh.read(path)
    except Exception as error:  # Malformed MSH files can raise reader and parsing errors.
        raise ValueError(f"Cannot read mesh ({type(error).__name__}): {error}") from error

    unsupported = sorted({block.type for block in mesh.cells if len(block.data)} - SUPPORTED_CELLS)
    if unsupported:
        raise ValueError(f"Unsupported mesh cells: {', '.join(unsupported)}")
    points = np.asarray(mesh.points, dtype=float)
    if points.ndim != 2 or points.shape[1] != 3 or not len(points) or not np.isfinite(points).all():
        raise ValueError("Expected finite three-coordinate mesh points")

    triangles, triangle_tags = read_cells(mesh, "triangle", 3)
    tetrahedra, tetra_tags = read_cells(mesh, "tetra", 4)
    if len(tetrahedra):
        faces, labels = tetra_surface(tetrahedra, triangles, triangle_tags, tetra_tags)
    elif len(triangles):
        faces, labels = triangles, [(2, int(tag)) for tag in triangle_tags]
    else:
        raise ValueError("The mesh contains no first-order triangles or tetrahedra")

    used, remapped = np.unique(faces, return_inverse=True)
    faces = remapped.reshape(-1, 3)
    coordinates = points[used]
    minimum, maximum = coordinates.min(axis=0), coordinates.max(axis=0)
    spans = maximum - minimum
    if not np.isfinite(spans).all() or not spans.max():
        raise ValueError("The displayed mesh must have finite, nonzero spatial extent")
    center = minimum + spans / 2
    planar = len(tetrahedra) == 0 and bool(spans[2] <= spans.max() * 1e-9)
    coordinates = (coordinates - center) / spans.max()
    if planar:
        coordinates[:, 2] = 0
    names = {(int(dimension), int(tag)): name for name, (tag, dimension) in mesh.field_data.items()}
    groups = {}
    for face, label in zip(faces.tolist(), labels):
        groups.setdefault(label, []).extend(face)
    face_groups = [
        {"name": names.get(key, f"物理组 {key[1]}" if key[1] else ""), "indices": indices}
        for key, indices in groups.items()
    ]
    edges = np.unique(np.sort(faces[:, TRIANGLE_EDGES].reshape(-1, 2), axis=1), axis=0)

    border_groups = []
    if not len(tetrahedra):
        # Physical curves refer to original node IDs, so map them to the displayed vertices.
        node_map = {node: index for index, node in enumerate(used.tolist())}
        lines, line_tags = read_cells(mesh, "line", 2)
        for tag in np.unique(line_tags):
            if tag == 0:
                continue
            indices = [node_map[node] for line in lines[line_tags == tag].tolist()
                       if all(node in node_map for node in line) for node in line]
            if indices:
                border_groups.append({"name": names.get((1, int(tag)), f"物理组 {tag}"), "indices": indices})

    return {
        "name": f"{path.parent.name}/{path.name}" if path.parent.name else path.name,
        "planar": planar,
        "nodes": len(points),
        "triangles": len(faces),
        "tetrahedra": len(tetrahedra),
        "spans": spans.tolist(),
        "positions": coordinates.ravel().tolist(),
        "faces": face_groups,
        "edges": edges.ravel().tolist(),
        "borders": border_groups,
    }


def write_preview(inputs, output):
    meshes = []
    for path in inputs:
        try:
            meshes.append(display_mesh(path))
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error

    # Labels and filenames can contain arbitrary text, including HTML closing tags.
    data = json.dumps(meshes, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    content = TEMPLATE.read_text(encoding="utf-8").replace("MESH_PREVIEW_PAYLOAD", data, 1)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as file:
        file.write(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mesh", nargs="+", type=Path, help="one or two .msh files")
    parser.add_argument("--output", "-o", required=True, type=Path, help="new .html file")
    args = parser.parse_args()
    if len(args.mesh) > 2:
        parser.error("provide one or two .msh files")
    if args.output.suffix.lower() != ".html":
        parser.error("output must have an .html suffix")
    try:
        write_preview(args.mesh, args.output)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    print(args.output.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
