"""Independently reread and audit planar MSH reference cases."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
from hashlib import file_digest
import json
import math
from pathlib import Path

import meshio
import numpy as np


@dataclass(frozen=True)
class Hole:
    name: str
    center: tuple[float, float]
    radius_mm: float = 4.0


@dataclass(frozen=True)
class Rectangle:
    name: str
    x_min: float
    y_min: float
    x_max: float
    y_max: float

    @property
    def area(self):
        return (self.x_max - self.x_min) * (self.y_max - self.y_min)


@dataclass(frozen=True)
class Plate:
    width_mm: float = 40.0
    height_mm: float = 24.0
    holes: tuple[Hole, ...] = ()
    notch: Rectangle | None = None
    obstacles: tuple[Rectangle, ...] = ()

    @property
    def cutouts(self):
        return ((self.notch,) if self.notch else ()) + self.obstacles

    @property
    def straight_boundaries(self):
        # Each edge is described by its fixed axis, coordinate and varying-axis endpoints.
        top_end = self.notch.x_min if self.notch else self.width_mm
        right_end = self.notch.y_min if self.notch else self.height_mm
        edges = {
            "left": (0, 0.0, 0.0, self.height_mm),
            "right": (0, self.width_mm, 0.0, right_end),
            "bottom": (1, 0.0, 0.0, self.width_mm),
            "top": (1, self.height_mm, 0.0, top_end),
        }
        if self.notch:
            notch = self.notch
            edges["notch_vertical"] = (0, notch.x_min, notch.y_min, notch.y_max)
            edges["notch_horizontal"] = (1, notch.y_min, notch.x_min, notch.x_max)
        for obstacle in self.obstacles:
            edges.update({
                f"{obstacle.name}_west": (0, obstacle.x_min, obstacle.y_min, obstacle.y_max),
                f"{obstacle.name}_east": (0, obstacle.x_max, obstacle.y_min, obstacle.y_max),
                f"{obstacle.name}_south": (1, obstacle.y_min, obstacle.x_min, obstacle.x_max),
                f"{obstacle.name}_north": (1, obstacle.y_max, obstacle.x_min, obstacle.x_max),
            })
        return edges

    @property
    def boundaries(self):
        return tuple(self.straight_boundaries) + tuple(hole.name for hole in self.holes)


CASES = {
    "rectangle": Plate(),
    "single-hole": Plate(holes=(Hole("hole", (20.0, 12.0)),)),
    "double-hole": Plate(60.0, 26.0, (Hole("hole_left", (16.0, 13.0)), Hole("hole_right", (44.0, 13.0)))),
    "l-shape": Plate(notch=Rectangle("notch", 16.0, 10.0, 40.0, 24.0)),
    "narrow-gap": Plate(obstacles=(
        Rectangle("left_obstacle", 8.0, 5.0, 19.6, 19.0),
        Rectangle("right_obstacle", 20.4, 5.0, 32.0, 19.0),
    )),
    "narrow-gap-training": Plate(obstacles=(
        Rectangle("left_obstacle", 8.0, 5.0, 19.4, 19.0),
        Rectangle("right_obstacle", 20.6, 5.0, 32.0, 19.0),
    )),
    "narrow-gap-validation": Plate(obstacles=(
        Rectangle("left_obstacle", 8.0, 5.0, 19.5, 19.0),
        Rectangle("right_obstacle", 20.5, 5.0, 32.0, 19.0),
    )),
    "narrow-gap-unseen": Plate(obstacles=(
        Rectangle("left_obstacle", 7.0, 4.0, 19.1, 20.0),
        Rectangle("right_obstacle", 20.0, 4.0, 33.0, 20.0),
    )),
    "narrow-gap-unseen-v2": Plate(obstacles=(
        Rectangle("left_obstacle", 6.5, 3.5, 18.6, 20.5),
        Rectangle("right_obstacle", 19.7, 3.5, 33.5, 20.5),
    )),
    "narrow-gap-unseen-v3": Plate(obstacles=(
        Rectangle("left_obstacle", 5.8, 3.2, 18.8, 20.8),
        Rectangle("right_obstacle", 19.8, 3.2, 34.2, 20.8),
    )),
    # Transfer family for the RL new-geometry pilot: three-hole topology,
    # never used in RL training (single/double-hole only).
    "triple-hole-aligned": Plate(60.0, 26.0, (
        Hole("hole_1", (12.0, 13.0)), Hole("hole_2", (30.0, 13.0)), Hole("hole_3", (48.0, 13.0)),
    )),
    "triple-hole-staggered": Plate(60.0, 26.0, (
        Hole("hole_1", (13.0, 8.0), 3.5), Hole("hole_2", (31.0, 15.0), 4.5), Hole("hole_3", (48.0, 9.0), 4.0),
    )),
    "triple-hole-mixed": Plate(60.0, 26.0, (
        Hole("hole_1", (15.0, 13.0), 5.0), Hole("hole_2", (34.0, 8.0), 3.0), Hole("hole_3", (50.0, 16.0), 4.0),
    )),
}
COORDINATE_TOLERANCE_MM = 1e-7
POLYGON_AREA_TOLERANCE_MM2 = 1e-8
HOLE_AREA_TOLERANCE_MM2 = 0.50
HOLE_PERIMETER_TOLERANCE_MM = 0.15
COARSE_HOLE_AREA_TOLERANCE_MM2 = 7.0
COARSE_HOLE_PERIMETER_TOLERANCE_MM = 1.0
MAX_REFINED_EDGE_RATIO = 0.5
CORNER_NEAR_DISTANCE_MM = 2.0
CORNER_FAR_DISTANCE_MM = 8.0
GAP_SECTION_POSITIONS = (0.16, 0.51, 0.84)
MIN_GAP_CELLS = 4
MIN_TRIANGLE_AREA_MM2 = 1e-12
LOW_SHAPE_QUALITY_THRESHOLD = 0.20


def refinement_boundary(case, refine):
    if case == "double-hole":
        if refine not in {"left", "right"}:
            raise ValueError("double-hole requires --refine left or --refine right")
        return f"hole_{refine}"
    if refine is not None:
        raise ValueError("--refine applies only to double-hole")
    return "hole" if case == "single-hole" else None


def mesh_cells(mesh, plate):
    expected = {name: 1 for name in plate.boundaries} | {"domain": 2}
    if mesh.field_data.keys() != expected.keys():
        raise ValueError(f"Expected physical groups {sorted(expected)}, found {sorted(mesh.field_data)}")

    groups = {}
    for name, (tag, dimension) in mesh.field_data.items():
        if dimension != expected[name] or tag <= 0 or (dimension, tag) in groups:
            raise ValueError(f"Invalid physical ID or dimension for group {name!r}")
        groups[dimension, tag] = name

    blocks = {name: [] for name in expected}
    physical = mesh.cell_data.get("gmsh:physical", [])
    if len(physical) != len(mesh.cells):
        raise ValueError("Physical group tags are missing from one or more cell blocks")
    for block, tags in zip(mesh.cells, physical):
        cells = block.data
        if block.type not in {"line", "triangle"}:
            raise ValueError(f"Unsupported cell type {block.type!r}")
        dimension = 1 if block.type == "line" else 2
        if cells.ndim != 2 or cells.shape[1] != dimension + 1 or len(cells) != len(tags):
            raise ValueError(f"Invalid connectivity or physical tags for {block.type} cells")
        if not np.issubdtype(cells.dtype, np.integer) or np.any(cells < 0) or np.any(cells >= len(mesh.points)):
            raise ValueError(f"Invalid node indices for {block.type} cells")
        for tag in np.unique(tags):
            name = groups.get((dimension, tag))
            if name is None:
                raise ValueError(f"Unknown physical tag {tag} in dimension {dimension}")
            blocks[name].append(cells[tags == tag])

    empty = [name for name, parts in blocks.items() if not parts]
    if empty:
        raise ValueError(f"Physical groups without cells: {empty}")
    cells = {name: np.concatenate(parts) for name, parts in blocks.items()}
    triangles = cells.pop("domain")
    return triangles, cells


def edge(a, b):
    return (a, b) if a < b else (b, a)


def check_topology(triangles, boundaries, expected_euler, failures):
    uses = defaultdict(list)
    for index, (a, b, c) in enumerate(triangles.tolist()):
        for first, last in ((a, b), (b, c), (c, a)):
            uses[edge(first, last)].append((index, first < last))

    lines = [edge(a, b) for cells in boundaries.values() for a, b in cells.tolist()]
    exterior = {key for key, incident in uses.items() if len(incident) == 1}
    if len(lines) != len(set(lines)) or set(lines) != exterior:
        failures.append("Boundary lines must cover all exterior triangle edges exactly once")

    neighbors = [[] for _ in triangles]
    invalid_edges = 0
    for incident in uses.values():
        if len(incident) == 2:
            (first, first_direction), (second, second_direction) = incident
            neighbors[first].append(second)
            neighbors[second].append(first)
            invalid_edges += first_direction == second_direction
        elif len(incident) > 2:
            invalid_edges += 1
    if invalid_edges:
        failures.append(f"{invalid_edges} interior edges have invalid incidence or orientation")

    visited = {0}
    pending = [0]
    while pending:
        for neighbor in neighbors[pending.pop()]:
            if neighbor not in visited:
                visited.add(neighbor)
                pending.append(neighbor)
    if len(visited) != len(triangles):
        failures.append("Triangles must form one edge-connected domain")

    euler = len(np.unique(triangles)) - len(uses) + len(triangles)
    if euler != expected_euler:
        failures.append(f"Expected Euler characteristic {expected_euler}, found {euler}")
    return euler


def check_boundaries(points, boundaries, plate, hole_tolerances, failures):
    straight = plate.straight_boundaries
    holes = {hole.name: hole for hole in plate.holes}
    hole_areas = {}
    metrics = {}
    for name, lines in boundaries.items():
        endpoints = points[lines]
        lengths = np.linalg.norm(endpoints[:, 1] - endpoints[:, 0], axis=1)
        length = float(lengths.sum())
        metrics[name] = {
            "segments": len(lines),
            "length_mm": length,
            "median_segment_length_mm": float(np.median(lengths)),
        }
        if np.any(lengths <= COORDINATE_TOLERANCE_MM):
            failures.append(f"Boundary {name!r} has zero or near-zero length segments")
        if name in straight:
            axis, coordinate, start, end = straight[name]
            spans = np.sort(endpoints[:, :, 1 - axis], axis=1)
            spans = spans[np.argsort(spans[:, 0])]
            if (np.any(np.abs(endpoints[:, :, axis] - coordinate) > COORDINATE_TOLERANCE_MM)
                    or abs(spans[0, 0] - start) > COORDINATE_TOLERANCE_MM
                    or abs(spans[-1, 1] - end) > COORDINATE_TOLERANCE_MM
                    or np.any(np.abs(spans[1:, 0] - spans[:-1, 1]) > COORDINATE_TOLERANCE_MM)):
                failures.append(f"Boundary {name!r} does not match its expected rectangle side")
            continue

        hole = holes[name]
        nodes = np.unique(lines)
        radial = points[nodes] - hole.center
        radii = np.linalg.norm(radial, axis=1)
        limits = hole_tolerances[name]
        if np.any(np.abs(radii - hole.radius_mm) > COORDINATE_TOLERANCE_MM):
            failures.append(f"Boundary {name!r} does not lie on its analytic circle")
        if abs(length - 2 * math.pi * hole.radius_mm) > limits["perimeter_mm"]:
            failures.append(f"Perimeter of {name!r} is outside its analytic tolerance")

        # A valid chord loop joins consecutive vertices in polar order around the hole.
        order = np.argsort(np.arctan2(radial[:, 1], radial[:, 0]))
        ordered_nodes = nodes[order].tolist()
        next_nodes = ordered_nodes[1:] + ordered_nodes[:1]
        if len(nodes) < 3 or {edge(a, b) for a, b in lines.tolist()} != {
            edge(a, b) for a, b in zip(ordered_nodes, next_nodes)
        }:
            failures.append(f"Boundary {name!r} must form one closed loop of consecutive circle chords")
        polygon = radial[order]
        successor = np.roll(polygon, -1, axis=0)
        area = float(np.sum(polygon[:, 0] * successor[:, 1] - polygon[:, 1] * successor[:, 0]) / 2)
        area_error = abs(area - math.pi * hole.radius_mm**2)
        if area_error > limits["area_mm2"]:
            failures.append(f"Area of {name!r} is outside its analytic tolerance")
        if len(holes) > 1:
            metrics[name].update(polygon_area_mm2=area, analytic_area_error_mm2=area_error)
        hole_areas[name] = area
    return metrics, hole_areas


def clipped_triangle_area(triangle, rectangle):
    # Clip against each box side so triangles that bridge a void are detected even
    # when all three of their vertices lie outside the void.
    polygon = triangle.tolist()
    for axis, bound, sign in ((0, rectangle.x_min, 1), (0, rectangle.x_max, -1),
                              (1, rectangle.y_min, 1), (1, rectangle.y_max, -1)):
        if len(polygon) < 3:
            return 0.0
        clipped = []
        for start, end in zip(polygon[-1:] + polygon[:-1], polygon):
            start_inside = sign * (start[axis] - bound) >= 0
            end_inside = sign * (end[axis] - bound) >= 0
            if start_inside != end_inside:
                fraction = (bound - start[axis]) / (end[axis] - start[axis])
                intersection = [a + fraction * (b - a) for a, b in zip(start, end)]
                intersection[axis] = bound
                clipped.append(intersection)
            if end_inside:
                clipped.append(end)
        polygon = clipped

    return abs(sum(x * v - y * u for (x, y), (u, v) in zip(polygon, polygon[1:] + polygon[:1]))) / 2


def check_cutouts(vertices, cutouts, failures):
    lower, upper = vertices.min(axis=1), vertices.max(axis=1)
    overlaps = {}
    for cutout in cutouts:
        possible = np.all(upper > (cutout.x_min, cutout.y_min), axis=1) & np.all(
            lower < (cutout.x_max, cutout.y_max), axis=1
        )
        overlap = math.fsum(clipped_triangle_area(triangle, cutout) for triangle in vertices[possible])
        overlaps[cutout.name] = overlap
        if overlap > POLYGON_AREA_TOLERANCE_MM2:
            failures.append(f"Triangles overlap excluded region {cutout.name!r}")
    return overlaps


def check_corner(vertices, notch, failures):
    corner = (notch.x_min, notch.y_min)
    distances = np.linalg.norm(vertices.mean(axis=1) - corner, axis=1)
    longest = np.linalg.norm(vertices - np.roll(vertices, 1, axis=1), axis=2).max(axis=1)
    near = longest[distances <= CORNER_NEAR_DISTANCE_MM]
    far = longest[distances >= CORNER_FAR_DISTANCE_MM]
    near_median = float(np.median(near)) if len(near) else None
    far_median = float(np.median(far)) if len(far) else None
    ratio = near_median / far_median if near_median is not None and far_median else None
    if ratio is None or ratio > MAX_REFINED_EDGE_RATIO:
        failures.append("Median longest edge near the concave corner must be at most half the far-field value")
    return {
        "point_mm": corner,
        "near_triangles": len(near),
        "far_triangles": len(far),
        "near_median_longest_edge_mm": near_median,
        "far_median_longest_edge_mm": far_median,
        "near_to_far_edge_ratio": ratio,
    }


def gap_intervals(vertices, y, west, east):
    intervals = []
    crossing = (vertices[:, :, 1].min(axis=1) <= y) & (vertices[:, :, 1].max(axis=1) > y)
    for triangle in vertices[crossing].tolist():
        xs = []
        for (ax, ay), (bx, by) in zip(triangle, triangle[1:] + triangle[:1]):
            if min(ay, by) <= y < max(ay, by):
                xs.append(ax + (y - ay) * (bx - ax) / (by - ay))
        start, end = max(west, min(xs)), min(east, max(xs))
        if end - start > COORDINATE_TOLERANCE_MM:
            intervals.append((start, end))
    return sorted(intervals)


def check_gap(vertices, obstacles, failures):
    left, right = obstacles
    west, east = left.x_max, right.x_min
    bottom, top = max(left.y_min, right.y_min), min(left.y_max, right.y_max)
    sections = []
    for position in GAP_SECTION_POSITIONS:
        y = bottom + position * (top - bottom)
        intervals = gap_intervals(vertices, y, west, east)
        lengths = [end - start for start, end in intervals]
        continuous = (bool(intervals) and abs(intervals[0][0] - west) <= COORDINATE_TOLERANCE_MM
                      and abs(intervals[-1][1] - east) <= COORDINATE_TOLERANCE_MM
                      and all(abs(start - end) <= COORDINATE_TOLERANCE_MM
                              for (_, end), (start, _) in zip(intervals, intervals[1:])))
        if not continuous:
            failures.append(f"Gap cross-section at y={y:g} mm is not covered exactly once")
        if len(intervals) < MIN_GAP_CELLS:
            failures.append(f"Gap cross-section at y={y:g} mm has fewer than {MIN_GAP_CELLS} triangle spans")
        sections.append({"y_mm": y, "triangle_spans": len(intervals), "covered_width_mm": math.fsum(lengths),
                         "max_span_mm": max(lengths, default=None)})
    return {"width_mm": east - west, "cross_sections": sections}


def triangle_statistics(points, triangles):
    vertices = points[triangles]
    ahead = np.roll(vertices, -1, axis=1) - vertices
    behind = np.roll(vertices, 1, axis=1) - vertices
    double_area = ahead[:, 0, 0] * behind[:, 0, 1] - ahead[:, 0, 1] * behind[:, 0, 0]
    areas = double_area / 2
    squared_edges = np.einsum("nki,nki->n", ahead, ahead)
    quality = np.divide(
        2 * math.sqrt(3) * np.abs(double_area), squared_edges,
        out=np.zeros_like(double_area), where=squared_edges > 0,
    )
    angles = np.degrees(np.arctan2(np.abs(double_area[:, None]), np.einsum("nki,nki->nk", ahead, behind)))
    return {
        "triangles": len(triangles),
        "mesh_area_mm2": float(np.abs(areas).sum()),
        "minimum_signed_area_mm2": float(areas.min()),
        "inverted_triangles": int(np.count_nonzero(areas < -MIN_TRIANGLE_AREA_MM2)),
        "degenerate_triangles": int(np.count_nonzero(np.abs(areas) <= MIN_TRIANGLE_AREA_MM2)),
        "min_shape_quality": float(quality.min()),
        "shape_quality_p05": float(np.quantile(quality, 0.05)),
        "low_shape_quality_fraction": float(np.mean(quality < LOW_SHAPE_QUALITY_THRESHOLD)),
        "min_angle_deg": float(angles.min()),
    }


def evaluate(path, case, *, refine=None):
    plate = CASES[case]
    refined = refinement_boundary(case, refine)
    hole_tolerances = {
        hole.name: (
            {"area_mm2": HOLE_AREA_TOLERANCE_MM2, "perimeter_mm": HOLE_PERIMETER_TOLERANCE_MM}
            if hole.name == refined else
            {"area_mm2": COARSE_HOLE_AREA_TOLERANCE_MM2, "perimeter_mm": COARSE_HOLE_PERIMETER_TOLERANCE_MM}
        )
        for hole in plate.holes
    }
    area_tolerance = sum(limits["area_mm2"] for limits in hole_tolerances.values()) or POLYGON_AREA_TOLERANCE_MM2
    failures = []
    report = {
        "status": "failed",
        "case": case,
        "mesh_file": path.name,
        "evaluator": {"meshio": meshio.__version__, "numpy": np.__version__},
        "low_shape_quality_threshold": LOW_SHAPE_QUALITY_THRESHOLD,
        "tolerances": {
            "boundary_coordinate_mm": COORDINATE_TOLERANCE_MM,
            "minimum_triangle_area_mm2": MIN_TRIANGLE_AREA_MM2,
            "analytic_area_mm2": area_tolerance,
            "polygon_area_mm2": POLYGON_AREA_TOLERANCE_MM2,
        },
        "failures": failures,
    }
    if case == "single-hole":
        report["tolerances"]["hole_perimeter_mm"] = HOLE_PERIMETER_TOLERANCE_MM
    elif case == "double-hole":
        report["refined_boundary"] = refined
        report["tolerances"]["holes"] = hole_tolerances
        report["tolerances"]["max_refined_to_coarse_edge_ratio"] = MAX_REFINED_EDGE_RATIO
    elif case == "l-shape":
        report["tolerances"].update(corner_near_radius_mm=CORNER_NEAR_DISTANCE_MM,
                                    corner_far_distance_mm=CORNER_FAR_DISTANCE_MM,
                                    max_corner_near_to_far_edge_ratio=MAX_REFINED_EDGE_RATIO)
    elif case in {
        "narrow-gap", "narrow-gap-training", "narrow-gap-validation",
        "narrow-gap-unseen", "narrow-gap-unseen-v2", "narrow-gap-unseen-v3",
    }:
        report["tolerances"]["min_gap_triangle_spans"] = MIN_GAP_CELLS
    try:
        with path.open("rb") as source:
            report["mesh_sha256"] = file_digest(source, "sha256").hexdigest()
        mesh = meshio.gmsh.read(path)
    except Exception as error:  # meshio raises different errors for invalid MSH input.
        failures.append(f"Cannot read MSH file: {type(error).__name__}: {error}")
        return report

    points = mesh.points
    if (points.ndim != 2 or points.shape[1] != 3 or not len(points) or not np.isfinite(points).all()
            or np.any(np.abs(points[:, 2]) > COORDINATE_TOLERANCE_MM)):
        failures.append("Expected finite planar nodes in the XY plane")
        return report
    points = points[:, :2]
    if (np.any(points < -COORDINATE_TOLERANCE_MM)
            or np.any(points > np.array([plate.width_mm, plate.height_mm]) + COORDINATE_TOLERANCE_MM)):
        failures.append("One or more nodes lie outside the rectangle bounds")
        return report

    try:
        triangles, boundaries = mesh_cells(mesh, plate)
    except ValueError as error:
        failures.append(str(error))
        return report

    metrics = triangle_statistics(points, triangles)
    report["metrics"] = metrics
    metrics["nodes"] = len(points)
    if metrics["degenerate_triangles"] or metrics["inverted_triangles"]:
        failures.append("Mesh contains degenerate or inverted triangles")
    euler = 1 - len(plate.holes) - len(plate.obstacles)
    metrics["euler_characteristic"] = check_topology(triangles, boundaries, euler, failures)
    boundary_metrics, hole_areas = check_boundaries(points, boundaries, plate, hole_tolerances, failures)
    metrics["boundaries"] = boundary_metrics
    if case == "double-hole":
        coarse, = hole_areas.keys() - {refined}
        key = "median_segment_length_mm"
        coarse_median = boundary_metrics[coarse][key]
        ratio = boundary_metrics[refined][key] / coarse_median if coarse_median > COORDINATE_TOLERANCE_MM else None
        metrics["refined_to_coarse_edge_ratio"] = ratio
        if ratio is None or ratio > MAX_REFINED_EDGE_RATIO:
            failures.append(f"Median edge length on {refined!r} must be at most half that on {coarse!r}")

    if plate.cutouts:
        vertices = points[triangles]
        metrics["excluded_region_overlap_mm2"] = check_cutouts(vertices, plate.cutouts, failures)
        if plate.notch:
            metrics["concave_corner"] = check_corner(vertices, plate.notch, failures)
        if plate.obstacles:
            metrics["gap"] = check_gap(vertices, plate.obstacles, failures)

    straight_area = plate.width_mm * plate.height_mm - sum(cutout.area for cutout in plate.cutouts)
    analytic_area = straight_area - math.pi * sum(hole.radius_mm**2 for hole in plate.holes)
    polygon_area = straight_area - sum(hole_areas.values())
    metrics["analytic_area_mm2"] = analytic_area
    metrics["analytic_area_error_mm2"] = abs(metrics["mesh_area_mm2"] - analytic_area)
    metrics["polygon_area_mm2"] = polygon_area
    metrics["polygon_area_error_mm2"] = abs(metrics["mesh_area_mm2"] - polygon_area)
    if metrics["analytic_area_error_mm2"] > area_tolerance:
        failures.append("Mesh area is outside the analytic area tolerance")
    if metrics["polygon_area_error_mm2"] > POLYGON_AREA_TOLERANCE_MM2:
        failures.append("Mesh area does not match the straight-edge boundary polygon")
    if not failures:
        report["status"] = "passed"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("mesh", type=Path)
    parser.add_argument("--refine", choices=("left", "right"), help="expected refined hole for double-hole")
    args = parser.parse_args()
    try:
        report = evaluate(args.mesh, args.case, refine=args.refine)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(report["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
