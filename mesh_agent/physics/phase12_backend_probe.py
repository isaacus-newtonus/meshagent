"""Phase 12 second-backend capability probe (Netgen/NGSolve).

Runs under an isolated venv with the real netgen-mesher installed
(``pip install ngsolve``); the main repository venv's unrelated ``netgen``
0.3.0 package does not provide ``netgen.occ`` and is detected as unavailable.
Protocol: configs/phase12_backend_probe.json.
"""

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import time

import numpy as np

from .static_milestone import (
    CENTER,
    LENGTH,
    THICKNESS,
    WIDTH,
    expected_areas,
    require,
)

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase12_backend_probe.json"
DEFAULT_STEP = ROOT / "artifacts" / "phase11" / "v1" / "plate-r4" / "geometry.step"
RADIUS_MM = 4.0
MAXH_MM = 2.6


def backend_available():
    try:
        from netgen.occ import OCCGeometry  # noqa: F401
    except Exception:
        return False
    return True


def classify_face_center(center):
    """Deterministic semantic region for a plate face by its centre."""
    x, y, z = (float(v) for v in center)
    tol = 1e-6
    if abs(x) <= tol:
        return "fixed_end"
    if abs(x - LENGTH) <= tol:
        return "load_end"
    if abs(y) <= tol:
        return "y_min"
    if abs(y - WIDTH) <= tol:
        return "y_max"
    if abs(z) <= tol:
        return "z_min"
    if abs(z - THICKNESS) <= tol:
        return "z_max"
    return "bore"


def tet_determinants(points, tetrahedra):
    points = np.asarray(points, dtype=float)
    tetrahedra = np.asarray(tetrahedra)
    vertices = points[tetrahedra]
    jacobian = (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1)
    return np.linalg.det(jacobian)


def triangle_areas(points, triangles):
    points = np.asarray(points, dtype=float)
    triangles = np.asarray(triangles)
    vertices = points[triangles]
    return np.linalg.norm(
        np.cross(vertices[:, 1] - vertices[:, 0], vertices[:, 2] - vertices[:, 0]),
        axis=1,
    ) / 2.0


def _value(obj, name):
    value = getattr(obj, name)
    return value() if callable(value) else value


def _point_id(value):
    try:
        return int(value)
    except TypeError:
        return int(value.nr)


def _mesh_arrays(mesh):
    # Copy: Coordinates() may be a view into NGMesh-owned memory that is
    # freed/reused once the mesh object is released (observed as garbage
    # rows on the FTC-11 mesh when the NGMesh object went out of scope).
    coordinates = np.array(mesh.Coordinates(), dtype=float)
    tets = np.array(
        [[_point_id(v) for v in element.vertices] for element in mesh.Elements3D()],
        dtype=int,
    )
    tris = np.array(
        [[_point_id(v) for v in element.vertices] for element in mesh.Elements2D()],
        dtype=int,
    )
    bc_indices = np.array([int(element.index) for element in mesh.Elements2D()], dtype=int)
    # Netgen point ids are 1-based in Elements3D/2D vertex lists.
    if tets.size and int(tets.max()) == len(coordinates):
        tets = tets - 1
        tris = tris - 1
    bc_names = {}
    for index in bc_indices.tolist():
        if index not in bc_names:
            bc_names[index] = mesh.GetBCName(index - 1)
    return coordinates, tets, tris, bc_indices, bc_names


def _generate(occ_geometry_cls, sew_cls, solid_cls, step_path, maxh):
    started = time.perf_counter()
    geo = occ_geometry_cls(str(step_path))
    solids = list(geo.solids)
    require(len(solids) == 1, f"Expected one solid, found {len(solids)}")
    faces = list(solids[0].faces)
    tagged = []
    face_records = []
    for face in faces:
        center = [float(v) for v in _value(face, "center")]
        name = classify_face_center(center)
        tagged.append(face.bc(name))
        face_records.append({"region": name, "center_mm": center,
                             "area_mm2": float(_value(face, "mass"))})
    rebuilt = occ_geometry_cls(solid_cls(sew_cls(tagged)))
    mesh = rebuilt.GenerateMesh(maxh=float(maxh))
    wall = time.perf_counter() - started
    return geo, face_records, mesh, wall


def run_probe(step_path=DEFAULT_STEP, output=None, maxh=MAXH_MM, gmsh_reference=None):
    from netgen.occ import OCCGeometry, Sew, Solid

    step_path = Path(step_path)
    require(step_path.is_file(), f"Frozen STEP case missing: {step_path}")
    expected = expected_areas(RADIUS_MM)
    analytic_volume = float((LENGTH * WIDTH - np.pi * RADIUS_MM**2) * THICKNESS)
    report = {
        "status": "failed",
        "backend": "NGSolve/netgen-mesher (isolated venv)",
        "versions": {},
        "environment": {"platform": platform.platform(),
                        "python": platform.python_version()},
        "step_path": str(step_path),
        "step_sha256": hashlib.sha256(step_path.read_bytes()).hexdigest(),
        "maxh_mm": float(maxh),
        "steps": {},
    }
    for package in ("ngsolve", "netgen-mesher", "netgen-occt"):
        try:
            metadata = importlib.metadata.metadata(package)
            report["versions"][package] = {
                "version": metadata["Version"],
                "license": metadata["License"],
                "license_expression": metadata["License-Expression"],
                "home_page": metadata["Home-page"],
            }
        except importlib.metadata.PackageNotFoundError:
            report["versions"][package] = None

    # P1/P2/P3: import, groups, tet validity.
    geo, face_records, mesh, wall_s = _generate(
        OCCGeometry, Sew, Solid, step_path, maxh
    )
    coordinates, tets, tris, bc_indices, bc_names = _mesh_arrays(mesh)
    determinants = tet_determinants(coordinates, tets)
    volume = float(np.abs(determinants).sum() / 6.0)
    areas = triangle_areas(coordinates, tris)
    region_areas = {}
    region_counts = {}
    for name in bc_names.values():
        region_areas.setdefault(name, 0.0)
        region_counts.setdefault(name, 0)
    for index, area in zip(bc_indices.tolist(), areas.tolist()):
        name = bc_names[index]
        region_areas[name] += float(area)
        region_counts[name] += 1
    expected_names = set(expected)
    face_areas_ok = all(
        abs(record["area_mm2"] - expected[record["region"]]) / expected[record["region"]] <= 1e-6
        for record in face_records
    ) and {record["region"] for record in face_records} == expected_names
    region_tolerances = {name: 1e-6 for name in expected_names}
    for name in ("z_min", "z_max", "bore"):
        region_tolerances[name] = 0.025
    region_areas_ok = set(region_areas) == expected_names and all(
        abs(region_areas[name] - expected[name]) / expected[name] <= region_tolerances[name]
        for name in expected_names
    )
    report["steps"]["P1_step_import"] = {
        "passed": bool(len(geo.solids) == 1 and len(face_records) == 7 and face_areas_ok),
        "solids": len(geo.solids),
        "faces": face_records,
    }
    report["steps"]["P2_physical_groups"] = {
        "passed": bool(region_areas_ok),
        "bc_names_by_index": {str(k): v for k, v in sorted(bc_names.items())},
        "region_triangle_counts": region_counts,
        "region_areas_mm2": region_areas,
        "region_area_relative_error": {
            name: abs(region_areas.get(name, 0.0) - expected[name]) / expected[name]
            for name in sorted(expected_names)
        },
    }
    all_positive = bool(np.all(determinants > 0))
    all_negative = bool(np.all(determinants < 0))
    report["steps"]["P3_tet_validity"] = {
        "passed": bool(
            len(tets) > 0 and (all_positive or all_negative)
            and abs(volume - analytic_volume) / analytic_volume <= 0.01
        ),
        "points": int(len(coordinates)),
        "tetrahedra": int(len(tets)),
        "surface_triangles": int(len(tris)),
        "min_signed_det": float(determinants.min()) if len(determinants) else None,
        "max_signed_det": float(determinants.max()) if len(determinants) else None,
        "volume_mm3": volume,
        "analytic_volume_mm3": analytic_volume,
        "volume_relative_error": abs(volume - analytic_volume) / analytic_volume,
        "generation_wall_time_s": wall_s,
    }

    # P4: illegal inputs.
    illegal = {}
    if output is not None:
        illegal_dir = Path(output) / "_illegal_inputs"
        illegal_dir.mkdir(parents=True, exist_ok=True)
    else:
        illegal_dir = Path(".")
    targets = {
        "nonexistent": illegal_dir / "does-not-exist.step",
        "garbage": illegal_dir / "garbage.step",
        "empty": illegal_dir / "empty.step",
    }
    targets["garbage"].write_text("this is not a STEP file\n", encoding="utf-8")
    targets["empty"].write_text("", encoding="utf-8")
    for name, path in targets.items():
        try:
            probe_geo = OCCGeometry(str(path))
            accepted = len(probe_geo.faces) > 0
            illegal[name] = {"rejected": not accepted, "detail": "accepted" if accepted else "empty geometry"}
        except Exception as error:
            illegal[name] = {"rejected": True,
                             "exception": type(error).__name__, "message": str(error)[:300]}
    report["steps"]["P4_illegal_input"] = {
        "passed": all(item["rejected"] for item in illegal.values()),
        "cases": illegal,
    }

    # P5: determinism (fresh import + generation).
    _, _, mesh2, wall2 = _generate(OCCGeometry, Sew, Solid, step_path, maxh)
    coordinates2, tets2, tris2, _, _ = _mesh_arrays(mesh2)
    hash1 = hashlib.sha256(np.ascontiguousarray(coordinates).tobytes()).hexdigest()
    hash2 = hashlib.sha256(np.ascontiguousarray(coordinates2).tobytes()).hexdigest()
    det2 = tet_determinants(coordinates2, tets2)
    volume2 = float(np.abs(det2).sum() / 6.0)
    report["steps"]["P5_determinism"] = {
        "passed": bool(
            len(coordinates2) == len(coordinates) and len(tets2) == len(tets)
            and len(tris2) == len(tris)
            and abs(volume2 - volume) / volume <= 1e-12
        ),
        "counts_run1": [int(len(coordinates)), int(len(tets)), int(len(tris))],
        "counts_run2": [int(len(coordinates2)), int(len(tets2)), int(len(tris2))],
        "volume_run1_mm3": volume,
        "volume_run2_mm3": volume2,
        "coordinates_sha256_run1": hash1,
        "coordinates_sha256_run2": hash2,
        "coordinates_identical": hash1 == hash2,
        "generation_wall_time_s_run2": wall2,
    }

    # P6: Gmsh comparison (loaded reference, capability level only).
    if gmsh_reference is not None and Path(gmsh_reference).is_file():
        gmsh_data = json.loads(Path(gmsh_reference).read_text(encoding="utf-8"))
        report["steps"]["P6_gmsh_comparison"] = {
            "passed": True,
            "netgen": {
                "tetrahedra": int(len(tets)),
                "volume_relative_error": report["steps"]["P3_tet_validity"]["volume_relative_error"],
                "generation_wall_time_s": wall_s,
            },
            "gmsh_uniform_reference": gmsh_data,
            "note": "Different sizing intent (uniform maxh vs Gmsh uniform at same nominal size in the reference file); capability-level comparison only, no mixed quality claims.",
        }
    else:
        report["steps"]["P6_gmsh_comparison"] = {
            "passed": False, "detail": "gmsh reference json not provided/found",
        }

    report["gates"] = {
        "all_probe_steps_pass": all(
            step["passed"] for step in report["steps"].values()
        ),
    }
    report["status"] = "passed" if report["gates"]["all_probe_steps_pass"] else "failed"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--step", type=Path, default=DEFAULT_STEP)
    parser.add_argument("--maxh", type=float, default=MAXH_MM)
    parser.add_argument("--gmsh-reference", type=Path)
    args = parser.parse_args()
    output = args.output
    if output.exists() and (output / "report.json").exists():
        parser.exit(1, f"Output already contains report.json: {output}\n")
    output.mkdir(parents=True, exist_ok=True)
    gmsh_reference = args.gmsh_reference or (output / "gmsh-reference.json")
    try:
        report = run_probe(args.step, output, args.maxh, gmsh_reference)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "versions": report["versions"],
        "steps": {name: step["passed"] for name, step in report["steps"].items()},
        "P3": report["steps"]["P3_tet_validity"],
        "P5_counts": report["steps"]["P5_determinism"]["counts_run1"],
        "P5_counts2": report["steps"]["P5_determinism"]["counts_run2"],
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
