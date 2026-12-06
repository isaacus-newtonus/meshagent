"""Three-dimensional STEP feature analysis and audited conservative repair."""

from hashlib import file_digest
import math
from pathlib import Path

import gmsh
import numpy as np


def _file_hash(path: Path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def _surface_parameter_bounds(dim, tag):
    p0, p1 = gmsh.model.getParametrizationBounds(dim, tag)
    u0, v0 = map(float, p0)
    u1, v1 = map(float, p1)
    return u0, u1, v0, v1


def _surface_curvature_samples(dim, tag):
    try:
        u0, u1, v0, v1 = _surface_parameter_bounds(dim, tag)
        samples = []
        for u in (u0, (u0 + u1) / 2, u1):
            for v in (v0, (v0 + v1) / 2, v1):
                samples.append(float(gmsh.model.getCurvature(dim, tag, (u, v))))
        return [value for value in samples if math.isfinite(value)]
    except Exception:
        return []


def _surface_normal_axis(dim, tag, surface_type):
    try:
        u0, u1, v0, v1 = _surface_parameter_bounds(dim, tag)
        normal = np.array(gmsh.model.getNormal(
            tag, [(u0 + u1) / 2, (v0 + v1) / 2],
        ), dtype=float)
        norm = np.linalg.norm(normal)
        if norm <= 1e-12:
            return None, None
        normal /= norm
        axis = None
        if surface_type == "Cylinder":
            second = np.array(gmsh.model.getNormal(
                tag, [u0 + 0.25 * (u1 - u0), (v0 + v1) / 2],
            ), dtype=float)
            axis = np.cross(normal, second)
            axis_norm = np.linalg.norm(axis)
            if axis_norm > 1e-12:
                axis /= axis_norm
            else:
                axis = None
        return normal.tolist(), axis.tolist() if axis is not None else None
    except Exception:
        return None, None


def analyze_step(path: Path) -> dict:
    path = Path(path)
    if path.suffix.lower() not in {".step", ".stp"} or not path.is_file():
        raise ValueError(f"Expected an existing STEP file: {path}")
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    try:
        gmsh.model.add("analysis")
        gmsh.model.occ.importShapes(str(path))
        gmsh.model.occ.synchronize()
        solids = gmsh.model.getEntities(3)
        surfaces = gmsh.model.getEntities(2)
        curves = gmsh.model.getEntities(1)
        points = gmsh.model.getEntities(0)
        surface_records = []
        curve_surfaces = {}
        for dim, tag in surfaces:
            bounds = list(gmsh.model.getBoundingBox(dim, tag))
            area = float(gmsh.model.occ.getMass(dim, tag))
            center = list(gmsh.model.occ.getCenterOfMass(dim, tag))
            curvature = _surface_curvature_samples(dim, tag)
            normal, axis = _surface_normal_axis(dim, tag, gmsh.model.getType(dim, tag))
            record = {
                "tag": tag,
                "type": gmsh.model.getType(dim, tag),
                "area_mm2": area,
                "center_mm": center,
                "bounding_box_mm": bounds,
                "span_mm": [bounds[3] - bounds[0], bounds[4] - bounds[1], bounds[5] - bounds[2]],
                "curvature_min_per_mm": min(curvature) if curvature else None,
                "curvature_max_per_mm": max(curvature) if curvature else None,
                "normal": normal,
                "axis": axis,
            }
            surface_records.append(record)
            for _, curve in gmsh.model.getBoundary([(dim, tag)], oriented=False):
                curve_surfaces.setdefault(curve, []).append(tag)
        adjacency = {str(tag): sorted({other for curve in gmsh.model.getBoundary([(2, tag)], oriented=False)
                                      for other in curve_surfaces.get(curve, []) if other != tag})
                     for _, tag in surfaces}
        hole_candidates = [record for record in surface_records
                           if record["type"] in {"Cylinder", "Cone", "Sphere", "Torus"}]
        thin_wall_candidates = [record for record in surface_records
                                if min(record["span_mm"]) < 1.0 and record["area_mm2"] < 50.0]
        small_feature_candidates = [record for record in surface_records
                                    if max(record["span_mm"]) < 2.0 or record["area_mm2"] < 1.0]
        solid_records = [{"tag": tag, "volume_mm3": float(gmsh.model.occ.getMass(3, tag))}
                         for _, tag in solids]
        return {
            "file": str(path),
            "sha256": _file_hash(path),
            "entity_counts": {"solids": len(solids), "surfaces": len(surfaces),
                              "curves": len(curves), "points": len(points)},
            "solids": solid_records,
            "surfaces": surface_records,
            "surface_adjacency": adjacency,
            "features": {
                "hole_candidates": hole_candidates,
                "thin_wall_candidates": thin_wall_candidates,
                "small_feature_candidates": small_feature_candidates,
            },
        }
    finally:
        gmsh.finalize()


def repair_step(input_path: Path, output_path: Path, *, authorize_topology_change: bool = False) -> dict:
    input_path = Path(input_path)
    output_path = Path(output_path)
    if output_path.exists():
        raise FileExistsError(output_path)
    before = analyze_step(input_path)
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    operations = []
    try:
        gmsh.model.add("repair")
        gmsh.model.occ.importShapes(str(input_path))
        gmsh.model.occ.synchronize()
        gmsh.model.occ.removeAllDuplicates()
        operations.append("remove_duplicates")
        if authorize_topology_change:
            gmsh.model.occ.healShapes(
                fixDegenerated=True, fixSmallEdges=True, fixSmallFaces=True,
                sewFaces=True, makeSolids=True,
            )
            operations.append("heal_shapes")
        gmsh.model.occ.synchronize()
        gmsh.write(str(output_path))
    finally:
        gmsh.finalize()
    after = analyze_step(output_path)
    before_volume = sum(record["volume_mm3"] for record in before["solids"])
    after_volume = sum(record["volume_mm3"] for record in after["solids"])
    before_area = sum(record["area_mm2"] for record in before["surfaces"])
    after_area = sum(record["area_mm2"] for record in after["surfaces"])
    return {
        "input": str(input_path),
        "output": str(output_path),
        "input_sha256": before["sha256"],
        "output_sha256": after["sha256"],
        "operations": operations,
        "topology_change_authorized": authorize_topology_change,
        "volume_relative_error": abs(after_volume - before_volume) / before_volume if before_volume else None,
        "area_relative_error": abs(after_area - before_area) / before_area if before_area else None,
        "before_entity_counts": before["entity_counts"],
        "after_entity_counts": after["entity_counts"],
        "before": before,
        "after": after,
    }


def create_thin_wall_box(path: Path):
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.model.add("thin-wall-box")
        outer = gmsh.model.occ.addBox(0, 0, 0, 20, 10, 2)
        inner = gmsh.model.occ.addBox(1, 1, 0.5, 18, 8, 1)
        gmsh.model.occ.cut([(3, outer)], [(3, inner)])
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def create_multi_hole_plate(path: Path):
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.model.add("multi-hole-plate")
        plate = gmsh.model.occ.addBox(0, 0, 0, 60, 26, 6)
        tools = [
            (3, gmsh.model.occ.addCylinder(16, 13, -1, 0, 0, 8, 4)),
            (3, gmsh.model.occ.addCylinder(44, 13, -1, 0, 0, 8, 4)),
        ]
        gmsh.model.occ.cut([(3, plate)], tools)
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
