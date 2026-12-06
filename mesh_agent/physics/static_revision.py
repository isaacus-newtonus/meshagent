"""Parameterized CAD revision and semantic rebinding for Phase 9."""

import argparse
from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import platform
import shutil

import gmsh
import meshio
import numpy as np
from scipy.spatial.transform import Rotation

from ..config import MeshSettings
from ..geometry3d import analyze_step
from ..step_evaluator import evaluate_step_mesh
from ..step_mesher import configure_mesh, load_step
from .calculix import find_ccx, solve_static
from .static_milestone import (
    BAND, E, GEOMETRY_TOL, LENGTH, NU, THICKNESS, TRACTION, WIDTH,
    digest, elastic_solve, expected_areas, export_step,
    require, verified_mesh, write_json,
)

TEMPLATE_VERSION = "perforated-plate-v6"
RADIUS_DOMAIN_MM = (2.0, 8.0)
REGIONS = ("fixed_end", "load_end", "y_min", "y_max", "z_min", "z_max", "bore")
TARGETS = ("end_mean_ux_mm", "annulus_mean_sigma_xx_mpa")


class AmbiguousRegionError(ValueError):
    def __init__(self, region, candidates, total_area, expected_area):
        self.region = region
        self.candidates = candidates
        self.total_area = total_area
        self.expected_area = expected_area
        super().__init__(
            f"Ambiguous semantic region {region}: candidate area {total_area} != {expected_area}"
        )


def clarification_request(error):
    return {
        "status": "requires_human",
        "region": error.region,
        "candidate_tags": [candidate["tag"] for candidate in error.candidates],
        "candidates": [
            {"tag": candidate["tag"], "center_mm": candidate["center_mm"],
             "area_mm2": candidate["area_mm2"], "axis": candidate.get("axis")}
            for candidate in error.candidates
        ],
        "candidate_total_area_mm2": error.total_area,
        "expected_area_mm2": error.expected_area,
        "automatic": False,
    }


def resolve_clarification(request, selected_tag, reason):
    require(request["status"] == "requires_human", "Clarification is not pending")
    require(selected_tag in request["candidate_tags"], "Selected tag is not a valid candidate")
    require(str(reason).strip(), "A human selection reason is required")
    return {**request, "status": "resolved", "selected_tag": selected_tag,
            "reason": str(reason).strip()}


@dataclass(frozen=True)
class RigidFrame:
    rotation: tuple = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    translation: tuple = (0.0, 0.0, 0.0)

    def __post_init__(self):
        object.__setattr__(self, "rotation", tuple(tuple(float(v) for v in row) for row in self.rotation))
        object.__setattr__(self, "translation", tuple(float(v) for v in self.translation))

    def validate(self):
        matrix = np.array(self.rotation, dtype=float)
        require(matrix.shape == (3, 3), "Coordinate frame rotation must be 3x3")
        require(len(self.translation) == 3, "Coordinate frame translation must have three values")
        require(np.all(np.isfinite(matrix)) and np.all(np.isfinite(self.translation)),
                "Coordinate frame must be finite")
        require(np.allclose(matrix @ matrix.T, np.eye(3), atol=1e-10),
                "Coordinate frame rotation must be orthonormal")
        require(np.isclose(np.linalg.det(matrix), 1.0, atol=1e-10),
                "Coordinate frame rotation must have determinant +1")

    @classmethod
    def from_axis_angle(cls, axis, angle_degrees, translation=(0.0, 0.0, 0.0)):
        axis = np.array(axis, dtype=float)
        require(np.linalg.norm(axis) > 1e-12, "Rotation axis must be nonzero")
        axis /= np.linalg.norm(axis)
        matrix = Rotation.from_rotvec(axis * np.deg2rad(angle_degrees)).as_matrix()
        return cls(tuple(tuple(row) for row in matrix), tuple(translation))

    def matrix(self):
        return np.array(self.rotation, dtype=float)

    def to_dict(self):
        return {"rotation": [list(row) for row in self.rotation],
                "translation": list(self.translation)}


@dataclass(frozen=True)
class PlateTemplate:
    radius_mm: float
    length_mm: float = LENGTH
    width_mm: float = WIDTH
    thickness_mm: float = THICKNESS
    frame: RigidFrame = field(default_factory=RigidFrame)

    def __post_init__(self):
        if isinstance(self.frame, dict):
            object.__setattr__(self, "frame", RigidFrame(**self.frame))

    def validate(self):
        require(RADIUS_DOMAIN_MM[0] <= self.radius_mm <= RADIUS_DOMAIN_MM[1],
                f"Bore radius {self.radius_mm} outside {RADIUS_DOMAIN_MM}")
        require(self.length_mm > 0 and self.width_mm > 0 and self.thickness_mm > 0,
                "Plate dimensions must be positive")
        require(self.length_mm == LENGTH and self.width_mm == WIDTH
                and self.thickness_mm == THICKNESS,
                "Phase 9 only supports the frozen 40 x 24 x 6 mm plate")
        self.frame.validate()

    def to_dict(self):
        return asdict(self)


def analysis_task(template, load_policy="constant_pressure"):
    template.validate()
    require(load_policy in {"constant_pressure", "constant_force"},
            f"Unsupported load policy: {load_policy}")
    return {
        "task_id": f"plate-r{template.radius_mm:g}",
        "template_version": TEMPLATE_VERSION,
        "parameters": template.to_dict(),
        "units": "N-mm-MPa",
        "physics": "linear_elasticity",
        "material": {"youngs_modulus_mpa": E, "poisson_ratio": NU},
        "load": {"type": "uniform_axial_traction", "pressure_mpa": TRACTION,
                 "policy": load_policy, "reference_area_mm2": WIDTH * THICKNESS,
                 "reference_force_n": TRACTION * WIDTH * THICKNESS},
        "constraints": {"fixed_end": [1, 2, 3]},
        "targets": list(TARGETS),
        "mesh": {"element": "C3D4", "global_size_mm": 1.8},
    }


def resolve_load(area_mm2, policy, reference_area_mm2=WIDTH * THICKNESS,
                 reference_force_n=TRACTION * WIDTH * THICKNESS):
    require(area_mm2 > 0, "Load area must be positive")
    if policy == "constant_pressure":
        pressure = TRACTION
        force = pressure * area_mm2
    else:
        force = reference_force_n
        pressure = force / area_mm2
    return {"policy": policy, "area_mm2": float(area_mm2),
            "pressure_mpa": float(pressure), "force_n": float(force)}


def _close(value, expected, tolerance=GEOMETRY_TOL):
    return abs(value - expected) <= tolerance


def _parallel(first, second, tolerance=1e-8):
    if first is None or second is None:
        return False
    return abs(float(np.dot(first, second))) >= 1.0 - tolerance


def _plane_candidates(analysis, template, axis, coordinate, area):
    rotation = template.frame.matrix()
    translation = np.array(template.frame.translation)
    sign = -1.0 if _close(coordinate, 0.0, 1e-5) else 1.0
    local_normal = np.zeros(3)
    local_normal[axis] = sign
    world_normal = rotation @ local_normal
    offset = coordinate + float(np.dot(world_normal, translation))
    candidates = []
    for surface in analysis["surfaces"]:
        if surface["type"] != "Plane":
            continue
        if (_parallel(surface.get("normal"), world_normal)
                and _close(float(np.dot(surface["center_mm"], world_normal)), offset, 1e-5)):
            candidates.append(surface)
    return candidates, world_normal, area


def _bore_candidates(analysis, template):
    rotation = template.frame.matrix()
    translation = np.array(template.frame.translation)
    local_center = np.array([template.length_mm / 2, template.width_mm / 2,
                             template.thickness_mm / 2])
    world_center = rotation @ local_center + translation
    world_axis = rotation @ np.array([0.0, 0.0, 1.0])
    expected_area = 2 * math.pi * template.radius_mm * template.thickness_mm
    candidates = []
    for surface in analysis["surfaces"]:
        if surface["type"] != "Cylinder":
            continue
        if (np.linalg.norm(np.array(surface["center_mm"]) - world_center) < 1e-5
                and _parallel(surface.get("axis"), world_axis)):
            candidates.append(surface)
    return candidates, world_axis, expected_area


def detect_symmetric_ambiguities(analysis, template):
    """Return a clarification request for multiple same-radius bore candidates."""
    template.validate()
    world_axis = template.frame.matrix() @ np.array([0.0, 0.0, 1.0])
    expected_area = 2 * math.pi * template.radius_mm * template.thickness_mm
    candidates = [
        surface for surface in analysis["surfaces"]
        if surface["type"] == "Cylinder"
        and _parallel(surface.get("axis"), world_axis)
        and math.isclose(surface["area_mm2"], expected_area, rel_tol=1e-6)
    ]
    candidates.sort(key=lambda surface: surface["center_mm"][0])
    if len(candidates) < 2:
        return None
    error = AmbiguousRegionError(
        "bore", candidates, sum(surface["area_mm2"] for surface in candidates), expected_area,
    )
    return clarification_request(error)


def bind_template(analysis, template):
    """Bind semantic regions using geometry evidence and explicit ambiguity rules."""
    template.validate()
    areas = expected_areas(template.radius_mm)
    planes = {
        "fixed_end": (0, 0.0), "load_end": (0, template.length_mm),
        "y_min": (1, 0.0), "y_max": (1, template.width_mm),
        "z_min": (2, 0.0), "z_max": (2, template.thickness_mm),
    }
    regions = {}
    for name in REGIONS:
        if name == "bore":
            candidates, cylinder_axis, expected_area = _bore_candidates(analysis, template)
            normal = None
        else:
            candidates, normal, expected_area = _plane_candidates(
                analysis, template, *planes[name], areas[name],
            )
            cylinder_axis = None
        require(candidates, f"Missing semantic region: {name}")
        total_area = sum(candidate["area_mm2"] for candidate in candidates)
        if not math.isclose(total_area, expected_area, rel_tol=1e-6):
            raise AmbiguousRegionError(name, candidates, total_area, expected_area)
        selected_tags = [candidate["tag"] for candidate in candidates]
        center = np.average([candidate["center_mm"] for candidate in candidates], axis=0,
                            weights=[candidate["area_mm2"] for candidate in candidates])
        regions[name] = {
            "status": "bound",
            "mapping_type": "one_to_one" if len(candidates) == 1 else "one_to_many",
            "candidate_tags": selected_tags,
            "selected_tags": selected_tags,
            "selected_tag": selected_tags[0] if len(selected_tags) == 1 else None,
            "rule": ("cylinder_type_center_radius_axis" if name == "bore"
                     else "plane_type_position_area"),
            "cad_area_mm2": total_area,
            "center_mm": center.tolist(),
            "normal": normal.tolist() if normal is not None else None,
            "cylinder_axis": cylinder_axis.tolist() if cylinder_axis is not None else None,
        }
    selected_tags = [tag for region in regions.values() for tag in region["selected_tags"]]
    require(len(selected_tags) == len(set(selected_tags)) == len(analysis["surfaces"])
            and set(selected_tags) == {surface["tag"] for surface in analysis["surfaces"]},
            "Semantic binding does not cover the CAD boundary exactly once")
    return {
        "template_version": TEMPLATE_VERSION,
        "geometry_sha256": analysis["sha256"],
        "parameters": template.to_dict(),
        "coordinate_frame": template.frame.to_dict(),
        "regions": regions,
        "coverage": {"surface_count": len(analysis["surfaces"]),
                     "bound_count": len(regions), "mapped_face_count": len(selected_tags),
                     "complete": True},
    }


def _transform_step_file(local_path, path, frame):
    rotation = frame.matrix()
    translation = np.array(frame.translation)
    if np.allclose(rotation, np.eye(3)) and np.allclose(translation, 0.0):
        shutil.copyfile(local_path, path)
        return Path(path)

    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("transformed_plate")
        gmsh.model.occ.importShapes(str(local_path))
        gmsh.model.occ.synchronize()
        entities = gmsh.model.getEntities()
        rotvec = Rotation.from_matrix(rotation).as_rotvec()
        angle = float(np.linalg.norm(rotvec))
        if angle > 1e-12:
            axis = rotvec / angle
            gmsh.model.occ.rotate(entities, 0.0, 0.0, 0.0, *axis, angle)
        gmsh.model.occ.translate(entities, *translation)
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    return Path(path)


def export_transformed_step(path, template):
    """Export a template STEP in its requested rigid coordinate frame."""
    template.validate()
    path = Path(path)
    local_path = path.with_name("geometry-local.step")
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        export_step(local_path, template.radius_mm)
    finally:
        gmsh.finalize()
    return _transform_step_file(local_path, path, template.frame)


def create_symmetric_plate_step(path, template):
    """Create a two-hole plate with symmetric bore candidates for clarification."""
    template.validate()
    path = Path(path)
    local_path = path.with_name("symmetric-local.step")
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("symmetric_plate")
        plate = gmsh.model.occ.addBox(
            0.0, 0.0, 0.0, template.length_mm, template.width_mm, template.thickness_mm,
        )
        centers = (template.length_mm * 0.3, template.length_mm * 0.7)
        holes = [
            gmsh.model.occ.addCylinder(
                x, template.width_mm / 2, -1.0, 0.0, 0.0,
                template.thickness_mm + 2.0, template.radius_mm,
            )
            for x in centers
        ]
        gmsh.model.occ.cut([(3, plate)], [(3, hole) for hole in holes])
        gmsh.model.occ.synchronize()
        gmsh.write(str(local_path))
    finally:
        gmsh.finalize()
    return _transform_step_file(local_path, path, template.frame)


def run_symmetric_probe(output):
    output = Path(output)
    output.mkdir(parents=True)
    template = PlateTemplate(4.0)
    step = create_symmetric_plate_step(output / "symmetric-plate.step", template)
    analysis = analyze_step(step)
    request = detect_symmetric_ambiguities(analysis, template)
    require(request is not None, "Symmetric probe did not produce multiple bore candidates")
    resolution = resolve_clarification(
        request, request["candidate_tags"][0],
        "human selected the left bore for the clarification probe",
    )
    report = {
        "status": "passed",
        "geometry_sha256": analysis["sha256"],
        "request": request,
        "resolution": resolution,
    }
    write_json(output / "report.json", report)
    return report


def export_split_face_step(path, template, region="load_end"):
    """Split one planar semantic region while keeping a single solid."""
    template.validate()
    require(region == "load_end", "Phase 9 v3 only supports splitting the load_end face")
    path = Path(path)
    local_path = path.with_name("geometry-local.step")
    split_local_path = path.with_name("geometry-split-local.step")
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        export_step(local_path, template.radius_mm)
    finally:
        gmsh.finalize()

    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("split_plate")
        gmsh.model.occ.importShapes(str(local_path))
        gmsh.model.occ.synchronize()
        tool = gmsh.model.occ.addBox(
            template.length_mm, 0.0, 0.0, 1.0,
            template.width_mm / 2, template.thickness_mm,
        )
        gmsh.model.occ.synchronize()
        gmsh.model.occ.fragment([(3, 1)], [(3, tool)], removeObject=True, removeTool=True)
        gmsh.model.occ.synchronize()
        solids = gmsh.model.getEntities(3)
        require(len(solids) == 2, "Face split did not produce one plate and one tool solid")
        volumes = {tag: float(gmsh.model.occ.getMass(3, tag)) for _, tag in solids}
        tool_tag = min(volumes, key=volumes.get)
        plate_tag = max(volumes, key=volumes.get)
        expected_volume = ((template.length_mm * template.width_mm
                            - math.pi * template.radius_mm**2) * template.thickness_mm)
        require(math.isclose(volumes[plate_tag], expected_volume, rel_tol=1e-7),
                "Face split changed the plate volume")
        gmsh.model.occ.remove([(3, tool_tag)], recursive=True)
        gmsh.model.occ.synchronize()
        require(gmsh.model.getEntities(3) == [(3, plate_tag)],
                "Face split did not preserve a single plate solid")
        gmsh.write(str(split_local_path))
    finally:
        gmsh.finalize()
    return _transform_step_file(split_local_path, path, template.frame)


def _merge_split_local_step(source_path, output_path, template):
    source_path = Path(source_path)
    output_path = Path(output_path)
    source_hash = digest(source_path)
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("merge_faces")
        gmsh.model.occ.importShapes(str(source_path))
        gmsh.model.occ.synchronize()
        load_faces = []
        for dim, tag in gmsh.model.getEntities(2):
            bounds = gmsh.model.getBoundingBox(dim, tag)
            if (gmsh.model.getType(dim, tag) == "Plane"
                    and abs(bounds[0] - template.length_mm) < 1e-5
                    and abs(bounds[3] - template.length_mm) < 1e-5):
                load_faces.append(tag)
        require(len(load_faces) == 2,
                f"Expected exactly two split load_end faces, found {len(load_faces)}")
        before_area = sum(float(gmsh.model.occ.getMass(2, tag)) for tag in load_faces)
        merged, _ = gmsh.model.occ.fuse(
            [(2, load_faces[0])], [(2, load_faces[1])],
            removeObject=False, removeTool=False,
        )
        require(len(merged) == 1 and merged[0][0] == 2,
                "Coplanar face fusion did not produce one merged face")
        merged_tag = merged[0][1]
        merged_area = float(gmsh.model.occ.getMass(2, merged_tag))
        expected_area = template.width_mm * template.thickness_mm
        require(math.isclose(before_area, expected_area, rel_tol=1e-7)
                and math.isclose(merged_area, expected_area, rel_tol=1e-7),
                "Face merge changed the load_end area")
        gmsh.model.occ.remove([(3, 1)], recursive=False)
        gmsh.model.occ.remove([(2, tag) for tag in load_faces], recursive=False)
        gmsh.model.occ.synchronize()
        surfaces = [tag for _, tag in gmsh.model.getEntities(2)]
        require(len(surfaces) == 7 and merged_tag in surfaces,
                "Face merge did not preserve the expected seven boundary faces")
        loop = gmsh.model.occ.addSurfaceLoop(surfaces, sewing=True)
        volume = gmsh.model.occ.addVolume([loop])
        gmsh.model.occ.synchronize()
        expected_volume = ((template.length_mm * template.width_mm
                            - math.pi * template.radius_mm**2) * template.thickness_mm)
        require(gmsh.model.getEntities(3) == [(3, volume)]
                and math.isclose(float(gmsh.model.occ.getMass(3, volume)),
                                 expected_volume, rel_tol=1e-7),
                "Face merge did not preserve a valid single solid")
        gmsh.write(str(output_path))
    finally:
        gmsh.finalize()
    return {
        "operation": "merge_coplanar_load_end",
        "source_sha256": source_hash,
        "output_sha256": digest(output_path),
        "source_face_count": 8,
        "output_face_count": 7,
        "merged_face_tags": load_faces,
        "merged_area_mm2": merged_area,
        "solid_volume_mm3": expected_volume,
        "sewing": True,
    }


def export_merged_face_step(path, template, region="load_end"):
    """Merge a split planar region and export it in the requested frame."""
    template.validate()
    require(region == "load_end", "Phase 9 v5 only supports merging the load_end face")
    path = Path(path)
    split_path = path.with_name("geometry-split-source.step")
    merged_path = path.with_name("geometry-merged-local.step")
    export_split_face_step(split_path, PlateTemplate(template.radius_mm), region)
    evidence = _merge_split_local_step(split_path, merged_path, template)
    _transform_step_file(merged_path, path, template.frame)
    evidence["output_sha256"] = digest(path)
    return path, evidence


def reexport_step(source_path, output_path):
    """Re-export an external STEP through OpenCASCADE with provenance."""
    source_path = Path(source_path)
    output_path = Path(output_path)
    require(source_path.is_file() and source_path.suffix.lower() in {".step", ".stp"},
            f"Expected an existing STEP file: {source_path}")
    source_hash = digest(source_path)
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("external_reexport")
        imported = gmsh.model.occ.importShapes(str(source_path), highestDimOnly=True)
        gmsh.model.occ.synchronize()
        solids = gmsh.model.getEntities(3)
        require(len(solids) == 1, f"Expected one external STEP solid, found {len(solids)}")
        gmsh.write(str(output_path))
    finally:
        gmsh.finalize()
    return {
        "type": "external_step",
        "source": str(source_path.resolve()),
        "source_sha256": source_hash,
        "output_sha256": digest(output_path),
        "importer": "gmsh_opencascade",
        "operations": ["import_step", "reexport_step"],
        "solid_count": len(solids),
        "imported_entities": len(imported),
    }


def generate_semantic_mesh(step, world_mesh_path, cad_binding, mesh_size, regions=REGIONS):
    """Generate a world-coordinate mesh using the rebound semantic face tags."""
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.RandomSeed", 1)
        solid, _ = load_step(step)
        groups = {name: list(cad_binding["regions"][name]["selected_tags"]) for name in regions}
        refinement_surfaces = [
            tag for name, tags in groups.items() if name.startswith("bore") for tag in tags
        ]
        configure_mesh(
            MeshSettings(global_size_mm=mesh_size, local_size_mm=mesh_size * 0.52,
                         transition_distance_mm=BAND),
            solid, refinement_surfaces, (), boundary_groups=groups,
        )
        gmsh.option.setNumber("Mesh.Binary", 1)
        gmsh.model.mesh.generate(3)
        gmsh.write(str(world_mesh_path))
    finally:
        gmsh.finalize()


def world_mesh_to_local(world_mesh_path, local_mesh_path, frame):
    """Convert mesh points to the template frame while preserving physical groups."""
    data = meshio.gmsh.read(world_mesh_path)
    rotation = frame.matrix()
    translation = np.array(frame.translation)
    data.points = (data.points - translation) @ rotation
    meshio.write(local_mesh_path, data, file_format="gmsh", binary=True)


def build_binding_evidence(cad_binding, mesh_binding, regions=REGIONS):
    mapping = {}
    for name in regions:
        cad = cad_binding["regions"][name]
        mesh = mesh_binding[name]
        mapping[name] = {
            "mapping_type": cad["mapping_type"],
            "cad_face_tags": cad["selected_tags"],
            "cad_area_mm2": cad["cad_area_mm2"],
            "normal": cad["normal"],
            "cylinder_axis": cad["cylinder_axis"],
            "mesh_physical_group": mesh["physical_group"],
            "mesh_area_mm2": mesh["mesh_area_mm2"],
            "max_vertex_offset_mm": mesh["max_vertex_offset_mm"],
            "solver_set": name.upper(),
            "solver_facets": mesh["solver_facets"],
            "solver_facet_count": len(mesh["solver_facets"]),
            "fixed_dofs": mesh.get("fixed_dofs", []),
            "fixed_components": mesh.get("fixed_components", []),
        }
    return {
        "geometry_sha256": cad_binding["geometry_sha256"],
        "template_version": TEMPLATE_VERSION,
        "coordinate_frame": cad_binding["coordinate_frame"],
        "solver_coordinate_frame": "template_local",
        "mapping": mapping,
        "coverage": cad_binding["coverage"],
    }


def downstream_artifacts(manifest, changed):
    """Return artifacts invalidated by a changed upstream node."""
    dependencies = manifest["dependencies"]
    stale = {changed}
    while True:
        added = {name for name, parents in dependencies.items() if set(parents) & stale}
        if added <= stale:
            return sorted(stale - {changed})
        stale |= added


def _write_manifest(output, template):
    files = {
        "design": output / "design.json",
        "geometry": output / "geometry.json",
        "cad_binding": output / "cad-binding.json",
        "mesh_world": output / "mesh-world.msh",
        "mesh": output / "mesh.msh",
        "binding_evidence": output / "binding-evidence.json",
        "scikit_result": output / "scikit-result.json",
        "calculix_result": output / "calculix/result.json",
    }
    for path in files.values():
        require(path.is_file(), f"Missing revision artifact: {path}")
    artifacts = {name: {"sha256": digest(path)} for name, path in files.items()}
    artifacts["task"] = {"sha256": digest(output / "task.json")}
    manifest = {
        "template_version": TEMPLATE_VERSION,
        "parameters": template.to_dict(),
        "dependencies": {
            "geometry": ["design"],
            "cad_binding": ["design", "geometry"],
            "mesh_world": ["geometry", "cad_binding"],
            "mesh": ["mesh_world", "design"],
            "binding_evidence": ["cad_binding", "mesh"],
            "scikit_result": ["mesh", "task"],
            "calculix_result": ["mesh", "task"],
        },
        "artifacts": artifacts,
    }
    write_json(output / "manifest.json", manifest)
    return manifest


def _run_from_step(template, output, step, geometry_source, load_policy,
                   executable, timeout, mesh_size):
    task = analysis_task(template, load_policy)
    task["mesh"]["global_size_mm"] = mesh_size
    task["geometry_source"] = geometry_source
    write_json(output / "task.json", task)
    write_json(output / "design.json", template.to_dict())

    analysis = analyze_step(step)
    write_json(output / "geometry.json", analysis)
    cad_binding = bind_template(analysis, template)
    write_json(output / "cad-binding.json", cad_binding)

    world_mesh_path = output / "mesh-world.msh"
    generate_semantic_mesh(step, world_mesh_path, cad_binding, mesh_size)
    world_audit = evaluate_step_mesh(world_mesh_path, boundary_groups=tuple(REGIONS))
    require(world_audit["status"] == "passed", "; ".join(world_audit["failures"]))
    mesh_path = output / "mesh.msh"
    world_mesh_to_local(world_mesh_path, mesh_path, template.frame)

    mesh, mesh_binding, audit = verified_mesh(mesh_path, template.radius_mm)
    scikit_result = elastic_solve(mesh, mesh_binding, template.radius_mm)
    scikit_result["mesh_sha256"] = audit["mesh_sha256"]
    scikit_result["tetrahedra"] = audit["metrics"]["tetrahedra"]
    write_json(output / "scikit-result.json", scikit_result)
    binding_evidence = build_binding_evidence(cad_binding, mesh_binding)
    write_json(output / "binding-evidence.json", binding_evidence)

    load = resolve_load(binding_evidence["mapping"]["load_end"]["mesh_area_mm2"],
                        load_policy)
    calculix_result, _, _ = solve_static(
        mesh_path, template.radius_mm, output / "calculix", executable, timeout,
    )
    write_json(output / "load-resolution.json", load)
    manifest = _write_manifest(output, template)
    return {
        "task": task, "template": template.to_dict(), "geometry": analysis,
        "geometry_source": geometry_source,
        "cad_binding": cad_binding, "binding_evidence": binding_evidence,
        "audit": audit, "world_audit": world_audit, "scikit_result": scikit_result,
        "calculix_result": calculix_result, "load": load, "manifest": manifest,
    }


def run_design(template, output, load_policy="constant_pressure", executable=None,
               timeout=300, mesh_size=1.8, split_region=None, merge_region=None):
    template.validate()
    output = Path(output)
    output.mkdir(parents=True)
    step = output / "geometry.step"
    operations = ["build_occ", "export_step"]
    merge_evidence = None
    require(not (split_region and merge_region),
            "split_region and merge_region are mutually exclusive")
    if merge_region:
        step, merge_evidence = export_merged_face_step(step, template, merge_region)
        operations.append(f"merge_{merge_region}")
    elif split_region:
        export_split_face_step(step, template, split_region)
        operations.append(f"split_{split_region}")
    else:
        export_transformed_step(step, template)
    if template.frame != RigidFrame():
        operations.append("rigid_transform")
    geometry_source = {
        "type": "parameterized_template",
        "operations": operations,
        "output_sha256": digest(step),
    }
    if merge_evidence:
        geometry_source["merge"] = merge_evidence
    return _run_from_step(template, output, step, geometry_source, load_policy,
                          executable, timeout, mesh_size)


def run_external_design(source_step, template, output, load_policy="constant_pressure",
                        executable=None, timeout=300, mesh_size=1.8):
    template.validate()
    output = Path(output)
    output.mkdir(parents=True)
    step = output / "geometry.step"
    geometry_source = reexport_step(source_step, step)
    return _run_from_step(template, output, step, geometry_source, load_policy,
                          executable, timeout, mesh_size)


def compare_revisions(before, after):
    numeric_keys = ("radius_mm", "length_mm", "width_mm", "thickness_mm")
    parameter_delta = {
        key: after["template"][key] - before["template"][key]
        for key in numeric_keys
    }
    frame_changed = before["template"]["frame"] != after["template"]["frame"]
    external_source_changed = (before["geometry_source"]["type"] !=
                               after["geometry_source"]["type"])
    merge_changed = ("merge" in after["geometry_source"]
                     and "merge" not in before["geometry_source"])
    mapping_delta = {
        name: {
            "before_type": before["cad_binding"]["regions"][name]["mapping_type"],
            "after_type": after["cad_binding"]["regions"][name]["mapping_type"],
            "before_faces": len(before["cad_binding"]["regions"][name]["selected_tags"]),
            "after_faces": len(after["cad_binding"]["regions"][name]["selected_tags"]),
        }
        for name in REGIONS
    }
    region_delta = {}
    for name in REGIONS:
        old = before["cad_binding"]["regions"][name]["cad_area_mm2"]
        new = after["cad_binding"]["regions"][name]["cad_area_mm2"]
        region_delta[name] = {
            "before_mm2": old, "after_mm2": new,
            "absolute_change_mm2": new - old,
            "relative_change": (new - old) / old,
        }
    target_delta = {}
    for solver in ("scikit_result", "calculix_result"):
        target_delta[solver] = {}
        for field in TARGETS:
            old = before[solver][field]
            new = after[solver][field]
            target_delta[solver][field] = {
                "before": old, "after": new,
                "absolute_change": new - old,
                "relative_change": (new - old) / old,
            }
    return {
        "parameter_delta": parameter_delta,
        "coordinate_frame_changed": frame_changed,
        "external_source_changed": external_source_changed,
        "face_merge_changed": merge_changed,
        "mapping_delta": mapping_delta,
        "region_area_delta": region_delta,
        "target_delta": target_delta,
        "binding_policy": "automatic_only_when_candidate_area_partition_and_exact_coverage",
        "dependency_invalidation": {
            "geometry_change": downstream_artifacts(before["manifest"], "geometry"),
            "task_change": downstream_artifacts(before["manifest"], "task"),
        },
    }


def rebinding_negative_cases(before, after):
    report = {}
    plate_analysis = after["geometry"]
    template = PlateTemplate(**after["template"])

    missing = json.loads(json.dumps(plate_analysis))
    missing["surfaces"] = [s for s in missing["surfaces"] if s["type"] != "Cylinder"]
    try:
        bind_template(missing, template)
    except ValueError as error:
        report["missing_region"] = {"status": "passed", "error": str(error)}
    else:
        report["missing_region"] = {"status": "failed", "error": "missing bore accepted"}

    ambiguous = json.loads(json.dumps(plate_analysis))
    cylinder = next(s for s in ambiguous["surfaces"] if s["type"] == "Cylinder")
    ambiguous["surfaces"].append({**cylinder, "tag": max(s["tag"] for s in ambiguous["surfaces"]) + 1})
    try:
        bind_template(ambiguous, template)
    except AmbiguousRegionError as error:
        report["ambiguous_region"] = {
            "status": "passed", "error": str(error),
            "clarification": clarification_request(error),
        }
    except ValueError as error:
        report["ambiguous_region"] = {"status": "passed", "error": str(error)}
    else:
        report["ambiguous_region"] = {"status": "failed", "error": "ambiguous bore accepted"}

    before_template = PlateTemplate(**before["template"])
    wrong_template = PlateTemplate(radius_mm=5.0, frame=before_template.frame)
    try:
        bind_template(before["geometry"], wrong_template)
    except ValueError as error:
        report["wrong_geometry"] = {"status": "passed", "error": str(error)}
    else:
        report["wrong_geometry"] = {"status": "failed", "error": "wrong radius accepted"}

    if template.frame != RigidFrame():
        wrong_frame = PlateTemplate(radius_mm=template.radius_mm, frame=RigidFrame())
        try:
            bind_template(plate_analysis, wrong_frame)
        except ValueError as error:
            report["wrong_frame"] = {"status": "passed", "error": str(error)}
        else:
            report["wrong_frame"] = {"status": "failed", "error": "wrong coordinate frame accepted"}

    if (after["geometry_source"]["type"] == "external_step"
            and before["template"]["radius_mm"] != after["template"]["radius_mm"]):
        try:
            bind_template(before["geometry"], template)
        except ValueError as error:
            report["external_source_mismatch"] = {"status": "passed", "error": str(error)}
        else:
            report["external_source_mismatch"] = {"status": "failed",
                                                   "error": "external source mismatch accepted"}

    if after["cad_binding"]["regions"]["load_end"]["mapping_type"] == "one_to_many":
        invalid = json.loads(json.dumps(plate_analysis))
        load_tags = set(after["cad_binding"]["regions"]["load_end"]["selected_tags"])
        duplicate = next(surface for surface in invalid["surfaces"] if surface["tag"] in load_tags)
        invalid["surfaces"].append({**duplicate, "tag": max(s["tag"] for s in invalid["surfaces"]) + 1})
        try:
            bind_template(invalid, template)
        except ValueError as error:
            report["invalid_split"] = {"status": "passed", "error": str(error)}
        else:
            report["invalid_split"] = {"status": "failed", "error": "invalid split area accepted"}
    return report


def run(output, before_radius=4.0, after_radius=6.0, executable=None, timeout=300,
        mesh_size=1.8, before_frame=None, after_frame=None,
        before_split_region=None, after_split_region=None,
        before_source_step=None, after_source_step=None,
        before_merge_region=None, after_merge_region=None):
    output = Path(output)
    output.mkdir(parents=True)
    require(not (before_source_step and (before_split_region or before_merge_region)),
            "External STEP source cannot be combined with before topology operations")
    require(not (after_source_step and (after_split_region or after_merge_region)),
            "External STEP source cannot be combined with after topology operations")
    before_template = PlateTemplate(before_radius, frame=before_frame or RigidFrame())
    after_template = PlateTemplate(after_radius, frame=after_frame or RigidFrame())
    if before_source_step:
        before = run_external_design(before_source_step, before_template, output / "before",
                                     executable=executable, timeout=timeout,
                                     mesh_size=mesh_size)
    else:
        before = run_design(before_template, output / "before", executable=executable,
                            timeout=timeout, mesh_size=mesh_size,
                            split_region=before_split_region, merge_region=before_merge_region)
    if after_source_step:
        after = run_external_design(after_source_step, after_template, output / "after",
                                    executable=executable, timeout=timeout,
                                    mesh_size=mesh_size)
    else:
        after = run_design(after_template, output / "after", executable=executable,
                           timeout=timeout, mesh_size=mesh_size,
                           split_region=after_split_region, merge_region=after_merge_region)
    comparison = compare_revisions(before, after)
    negative = rebinding_negative_cases(before, after)
    require(all(case["status"] == "passed" for case in negative.values()),
            f"Rebinding negative cases failed: {negative}")
    clarification = run_symmetric_probe(output / "symmetric-probe")
    report = {
        "status": "passed",
        "phase": 9,
        "scope": "single perforated plate revision with optional external STEP, rigid frame, face split and merge",
        "template_version": TEMPLATE_VERSION,
        "environment": {"platform": platform.platform(), "python": platform.python_version(),
                        "meshio": meshio.__version__, "numpy": np.__version__,
                        "ccx": find_ccx(executable)},
        "before": {"parameters": before["template"],
                   "geometry_source": before["geometry_source"],
                   "binding_summary": {
                       name: {"mapping_type": before["cad_binding"]["regions"][name]["mapping_type"],
                              "face_count": len(before["cad_binding"]["regions"][name]["selected_tags"])}
                       for name in REGIONS
                   },
                   "scikit_result": before["scikit_result"],
                   "calculix_result": before["calculix_result"]},
        "after": {"parameters": after["template"],
                  "geometry_source": after["geometry_source"],
                  "binding_summary": {
                      name: {"mapping_type": after["cad_binding"]["regions"][name]["mapping_type"],
                             "face_count": len(after["cad_binding"]["regions"][name]["selected_tags"])}
                      for name in REGIONS
                  },
                  "scikit_result": after["scikit_result"],
                  "calculix_result": after["calculix_result"]},
        "comparison": comparison,
        "negative": negative,
        "clarification": clarification,
        "summary": {"design_versions": 2, "semantic_regions": len(REGIONS),
                    "negative_cases": len(negative), "clarification_cases": 1,
                    "all_expected_failures_observed": True},
    }
    write_json(output / "report.json", report)
    sums = []
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            sums.append(f"{digest(path)}  {path.relative_to(output)}")
    (output / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    return report


def _frame_from_args(axis, angle_degrees, translation):
    if abs(angle_degrees) < 1e-12:
        return RigidFrame(translation=translation)
    return RigidFrame.from_axis_angle(axis, angle_degrees, translation)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New output directory")
    parser.add_argument("--before-radius", type=float, default=4.0)
    parser.add_argument("--after-radius", type=float, default=6.0)
    parser.add_argument("--mesh-size", type=float, default=1.8)
    parser.add_argument("--before-axis", type=float, nargs=3, default=[0.0, 0.0, 1.0])
    parser.add_argument("--before-angle-deg", type=float, default=0.0)
    parser.add_argument("--before-translation", type=float, nargs=3, default=[0.0, 0.0, 0.0])
    parser.add_argument("--after-axis", type=float, nargs=3, default=[0.0, 0.0, 1.0])
    parser.add_argument("--after-angle-deg", type=float, default=0.0)
    parser.add_argument("--after-translation", type=float, nargs=3, default=[0.0, 0.0, 0.0])
    parser.add_argument("--before-split-region", choices=["none", "load_end"], default="none")
    parser.add_argument("--after-split-region", choices=["none", "load_end"], default="none")
    parser.add_argument("--before-merge-region", choices=["none", "load_end"], default="none")
    parser.add_argument("--after-merge-region", choices=["none", "load_end"], default="none")
    parser.add_argument("--before-source-step", type=Path, help="External STEP for the before design")
    parser.add_argument("--after-source-step", type=Path, help="External STEP for the after design")
    parser.add_argument("--ccx", help="Path to the CalculiX ccx executable")
    parser.add_argument("--timeout", type=float, default=300)
    args = parser.parse_args()
    try:
        before_frame = _frame_from_args(args.before_axis, args.before_angle_deg,
                                        args.before_translation)
        after_frame = _frame_from_args(args.after_axis, args.after_angle_deg,
                                       args.after_translation)
        before_split = None if args.before_split_region == "none" else args.before_split_region
        after_split = None if args.after_split_region == "none" else args.after_split_region
        before_merge = None if args.before_merge_region == "none" else args.before_merge_region
        after_merge = None if args.after_merge_region == "none" else args.after_merge_region
        run(args.output, args.before_radius, args.after_radius, args.ccx,
            args.timeout, args.mesh_size, before_frame, after_frame,
            before_split, after_split, args.before_source_step, args.after_source_step,
            before_merge, after_merge)
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 9 revision comparison passed: {args.output}")


if __name__ == "__main__":
    main()
