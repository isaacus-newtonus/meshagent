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

TEMPLATE_VERSION = "perforated-plate-v2"
RADIUS_DOMAIN_MM = (2.0, 8.0)
REGIONS = ("fixed_end", "load_end", "y_min", "y_max", "z_min", "z_max", "bore")
TARGETS = ("end_mean_ux_mm", "annulus_mean_sigma_xx_mpa")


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
        if (math.isclose(surface["area_mm2"], area, rel_tol=1e-6)
                and _parallel(surface.get("normal"), world_normal)
                and _close(float(np.dot(surface["center_mm"], world_normal)), offset, 1e-5)):
            candidates.append(surface)
    return candidates, world_normal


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
        if (math.isclose(surface["area_mm2"], expected_area, rel_tol=1e-6)
                and np.linalg.norm(np.array(surface["center_mm"]) - world_center) < 1e-5
                and _parallel(surface.get("axis"), world_axis)):
            candidates.append(surface)
    return candidates, world_axis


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
            candidates, cylinder_axis = _bore_candidates(analysis, template)
            normal = None
        else:
            candidates, normal = _plane_candidates(
                analysis, template, *planes[name], areas[name],
            )
            cylinder_axis = None
        require(candidates, f"Missing semantic region: {name}")
        require(len(candidates) == 1, f"Ambiguous semantic region {name}: {len(candidates)} candidates")
        selected = candidates[0]
        regions[name] = {
            "status": "bound",
            "candidate_tags": [candidate["tag"] for candidate in candidates],
            "selected_tag": selected["tag"],
            "rule": ("cylinder_type_center_radius_axis" if name == "bore"
                     else "plane_type_position_area"),
            "cad_area_mm2": selected["area_mm2"],
            "center_mm": selected["center_mm"],
            "normal": normal.tolist() if normal is not None else None,
            "cylinder_axis": cylinder_axis.tolist() if cylinder_axis is not None else None,
        }
    selected_tags = [region["selected_tag"] for region in regions.values()]
    require(len(set(selected_tags)) == len(analysis["surfaces"]) == len(regions),
            "Semantic binding does not cover the CAD boundary exactly once")
    return {
        "template_version": TEMPLATE_VERSION,
        "geometry_sha256": analysis["sha256"],
        "parameters": template.to_dict(),
        "coordinate_frame": template.frame.to_dict(),
        "regions": regions,
        "coverage": {"surface_count": len(analysis["surfaces"]),
                     "bound_count": len(regions), "complete": True},
    }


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
    rotation = template.frame.matrix()
    translation = np.array(template.frame.translation)
    if np.allclose(rotation, np.eye(3)) and np.allclose(translation, 0.0):
        shutil.copyfile(local_path, path)
        return path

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
    return path


def generate_semantic_mesh(step, world_mesh_path, cad_binding, mesh_size):
    """Generate a world-coordinate mesh using the rebound semantic face tags."""
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.RandomSeed", 1)
        solid, _ = load_step(step)
        groups = {name: [cad_binding["regions"][name]["selected_tag"]] for name in REGIONS}
        configure_mesh(
            MeshSettings(global_size_mm=mesh_size, local_size_mm=mesh_size * 0.52,
                         transition_distance_mm=BAND),
            solid, groups["bore"], (), boundary_groups=groups,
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


def build_binding_evidence(cad_binding, mesh_binding):
    mapping = {}
    for name in REGIONS:
        cad = cad_binding["regions"][name]
        mesh = mesh_binding[name]
        mapping[name] = {
            "cad_face_tag": cad["selected_tag"],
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


def run_design(template, output, load_policy="constant_pressure", executable=None,
               timeout=300, mesh_size=1.8):
    template.validate()
    output = Path(output)
    output.mkdir(parents=True)
    task = analysis_task(template, load_policy)
    task["mesh"]["global_size_mm"] = mesh_size
    write_json(output / "task.json", task)
    write_json(output / "design.json", template.to_dict())

    step = output / "geometry.step"
    export_transformed_step(step, template)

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
        "cad_binding": cad_binding, "binding_evidence": binding_evidence,
        "audit": audit, "world_audit": world_audit, "scikit_result": scikit_result,
        "calculix_result": calculix_result, "load": load, "manifest": manifest,
    }


def compare_revisions(before, after):
    numeric_keys = ("radius_mm", "length_mm", "width_mm", "thickness_mm")
    parameter_delta = {
        key: after["template"][key] - before["template"][key]
        for key in numeric_keys
    }
    frame_changed = before["template"]["frame"] != after["template"]["frame"]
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
        "region_area_delta": region_delta,
        "target_delta": target_delta,
        "binding_policy": "automatic_only_when_single_candidate_and_exact_coverage",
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
    return report


def run(output, before_radius=4.0, after_radius=6.0, executable=None, timeout=300,
        mesh_size=1.8, before_frame=None, after_frame=None):
    output = Path(output)
    output.mkdir(parents=True)
    before = run_design(PlateTemplate(before_radius, frame=before_frame or RigidFrame()),
                        output / "before", executable=executable,
                        timeout=timeout, mesh_size=mesh_size)
    after = run_design(PlateTemplate(after_radius, frame=after_frame or RigidFrame()),
                       output / "after", executable=executable,
                       timeout=timeout, mesh_size=mesh_size)
    comparison = compare_revisions(before, after)
    negative = rebinding_negative_cases(before, after)
    require(all(case["status"] == "passed" for case in negative.values()),
            f"Rebinding negative cases failed: {negative}")
    report = {
        "status": "passed",
        "phase": 9,
        "scope": "single perforated plate parameter revision with optional rigid frame",
        "template_version": TEMPLATE_VERSION,
        "environment": {"platform": platform.platform(), "python": platform.python_version(),
                        "meshio": meshio.__version__, "numpy": np.__version__,
                        "ccx": find_ccx(executable)},
        "before": {"parameters": before["template"],
                   "scikit_result": before["scikit_result"],
                   "calculix_result": before["calculix_result"]},
        "after": {"parameters": after["template"],
                  "scikit_result": after["scikit_result"],
                  "calculix_result": after["calculix_result"]},
        "comparison": comparison,
        "negative": negative,
        "summary": {"design_versions": 2, "semantic_regions": len(REGIONS),
                    "negative_cases": len(negative), "all_expected_failures_observed": True},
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
    parser.add_argument("--ccx", help="Path to the CalculiX ccx executable")
    parser.add_argument("--timeout", type=float, default=300)
    args = parser.parse_args()
    try:
        before_frame = _frame_from_args(args.before_axis, args.before_angle_deg,
                                        args.before_translation)
        after_frame = _frame_from_args(args.after_axis, args.after_angle_deg,
                                       args.after_translation)
        run(args.output, args.before_radius, args.after_radius, args.ccx,
            args.timeout, args.mesh_size, before_frame, after_frame)
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 9 revision comparison passed: {args.output}")


if __name__ == "__main__":
    main()
