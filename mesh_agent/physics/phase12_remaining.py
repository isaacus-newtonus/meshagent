"""Phase 12 remaining assessments: FTC-11 dual-backend, graded-field
correspondence, and WP1 screening equivalence on the Netgen backend.

Protocol: configs/phase12_remaining_assessment.json. Runs under the isolated
NGSolve venv; pure helpers are importable in the main venv.
"""

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import tempfile
import time

import numpy as np

from .phase12_backend_probe import _mesh_arrays, _value, tet_determinants, triangle_areas
from .phase12_migration import _face_records, _skfem_binding, classify_faces
from .phase13_design import Design, expected_areas as design_expected_areas
from .phase13_design import export_step as export_design_step
from .phase13_design import solve_scikit
from .static_milestone import CENTER, LENGTH, WIDTH, expected_areas, require

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase12_remaining_assessment.json"
FTC_STEP = ROOT / "examples" / "external" / "nist" / "nist_ftc_11_asme1_rb.stp"
FTC_BINDING = ROOT / "artifacts" / "phase12" / "external-nist-ftc11-v1" / "cad-binding.json"
PLATE_STEP = ROOT / "artifacts" / "phase11" / "v1" / "plate-r4" / "geometry.step"
WP1_REPORT = ROOT / "artifacts" / "phase13" / "wp1-v1" / "report.json"
TARGETS = ("end_mean_ux_mm", "annulus_mean_sigma_xx_mpa")
LIMITS = {"end_mean_ux_mm": 0.0025, "annulus_mean_sigma_xx_mpa": 12.0}


def classify_ftc_faces(face_records, signatures):
    """Match Netgen face records to frozen cad-binding signatures (pure)."""
    errors = []
    candidates = {name: [] for name in signatures}
    for index, record in enumerate(face_records):
        center = np.asarray(record["center_mm"], dtype=float)
        bbox = np.asarray(record["bounding_box"], dtype=float)
        matched = []
        for name, signature in signatures.items():
            if abs(record["area_mm2"] - signature["cad_area_mm2"]) / signature["cad_area_mm2"] > 1e-6:
                continue
            if not np.all(np.abs(center - np.asarray(signature["center_mm"])) <= 1e-6):
                continue
            if not np.all(np.abs(bbox - np.asarray(signature["bounding_box_mm"])) <= 1e-4):
                continue
            kind = signature.get("geometry_kind", "")
            curved = record["normal_variation"] > 0.1
            if kind == "plane_z" and curved:
                continue
            if kind in ("cylinder", "torus") and not curved:
                continue
            matched.append(name)
        if len(matched) != 1:
            errors.append(f"face {index}: {len(matched)} candidates {matched}")
        else:
            candidates[matched[0]].append(index)
    mapping = {}
    for region, indices in candidates.items():
        if len(indices) != 1:
            errors.append(f"region {region}: {len(indices)} candidates {indices}")
        else:
            mapping[region] = indices[0]
    if len(mapping) != len(signatures):
        errors.append(f"incomplete mapping: {sorted(mapping)}")
    return mapping, errors


def near_far_edge_ratio(coordinates, tetrahedra, center_xy=(20.0, 12.0),
                        radius=4.0, band=2.0, far_radius=16.0):
    """Median near-bore / far-field tet edge-length ratio (pure)."""
    coordinates = np.asarray(coordinates, dtype=float)
    tetrahedra = np.asarray(tetrahedra)
    vertices = coordinates[tetrahedra]
    edges = [
        np.linalg.norm(vertices[:, a] - vertices[:, b], axis=1)
        for a, b in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
    ]
    mean_edge = np.mean(edges, axis=0)
    centroids = vertices.mean(axis=1)
    radial = np.hypot(centroids[:, 0] - center_xy[0], centroids[:, 1] - center_xy[1])
    near = mean_edge[(radial >= radius) & (radial <= radius + band)]
    far = mean_edge[radial > far_radius]
    require(len(near) and len(far), "Near/far element sets must be non-empty")
    return {
        "near_median_edge_mm": float(np.median(near)),
        "far_median_edge_mm": float(np.median(far)),
        "ratio": float(np.median(near) / np.median(far)),
        "near_count": int(len(near)),
        "far_count": int(len(far)),
    }


def screening_agreement(netgen_records, gmsh_screening):
    """Verdict agreement + median target differences for WP1 screening designs."""
    gmsh_by_design = {}
    for record in gmsh_screening:
        design = record["design"]
        key = (round(float(design["radius_mm"]), 6), round(float(design["thickness_mm"]), 6))
        gmsh_by_design[key] = record
    agreements = 0
    diffs = {target: [] for target in TARGETS}
    compared = 0
    for record in netgen_records:
        if record["status"] != "passed":
            continue
        key = (round(float(record["design"]["radius_mm"]), 6),
               round(float(record["design"]["thickness_mm"]), 6))
        reference = gmsh_by_design.get(key)
        if reference is None or reference["status"] != "passed":
            continue
        compared += 1
        netgen_verdict = all(record["targets"][t] <= LIMITS[t] for t in TARGETS)
        if netgen_verdict == bool(reference["raw_constraints_met"]):
            agreements += 1
        for target in TARGETS:
            gmsh_value = float(reference["level"]["targets"][target])
            diffs[target].append(
                abs(float(record["targets"][target]) - gmsh_value) / abs(gmsh_value)
            )
    return {
        "compared": compared,
        "agreements": agreements,
        "median_relative_diff": {
            target: float(np.median(values)) if values else None
            for target, values in diffs.items()
        },
    }


def _face_bbox(face):
    box = _value(face, "bounding_box")
    values = []

    def flatten(item):
        if hasattr(item, "x") and hasattr(item, "y") and hasattr(item, "z"):
            for accessor in ("x", "y", "z"):
                component = getattr(item, accessor)
                values.append(float(component() if callable(component) else component))
        elif isinstance(item, (list, tuple)):
            for sub in item:
                flatten(sub)
        else:
            values.append(float(item))

    flatten(box)
    require(len(values) == 6, f"Unexpected face bounding box shape: {values}")
    return values


def _tagged_rebuild(geo, region_by_face_index):
    from netgen.occ import Sew, Solid

    solids = list(geo.solids)
    require(len(solids) == 1, "Expected one solid")
    tagged = []
    for index, face in enumerate(solids[0].faces):
        tagged.append(face.bc(region_by_face_index[index]))
    return Sew, Solid(tagged)


def _generate_netgen(step_path, region_by_face_index, maxh, face_maxh_byRegion=None):
    from netgen.occ import OCCGeometry, Sew, Solid

    geo = OCCGeometry(str(step_path))
    solids = list(geo.solids)
    require(len(solids) == 1, "Expected one solid")
    solid_faces = list(solids[0].faces)
    tagged = []
    for index, face in enumerate(solid_faces):
        tagged.append(face.bc(region_by_face_index[index]))
    rebuilt = OCCGeometry(Solid(Sew(tagged)))
    if face_maxh_byRegion:
        for index, face in enumerate(rebuilt.faces):
            region = region_by_face_index[index]
            if region in face_maxh_byRegion:
                rebuilt.SetFaceMeshsize(index, float(face_maxh_byRegion[region]))
    started = time.perf_counter()
    mesh = rebuilt.GenerateMesh(maxh=float(maxh))
    return mesh, time.perf_counter() - started


def _tier1_ftc(output_dir):
    from netgen.occ import OCCGeometry

    binding = json.loads(FTC_BINDING.read_text(encoding="utf-8"))
    signatures = binding["regions"]
    geo = OCCGeometry(str(FTC_STEP))
    records = _face_records(geo)
    for record, face in zip(records, geo.faces):
        record["bounding_box"] = _face_bbox(face)
    mapping, errors = classify_ftc_faces(records, signatures)
    result = {"passed": False, "mapping": mapping, "errors": errors,
              "face_records": records}
    require(not errors, f"FTC binding classification failed: {errors}")
    region_by_index = {idx: name for name, idx in mapping.items()}
    mesh, wall = _generate_netgen(
        FTC_STEP, region_by_index, maxh=1.2,
        face_maxh_byRegion={"outer_torus": 0.6, "inner_torus": 0.6},
    )
    coordinates, tets, tris, bc_indices, names_by_index = _mesh_arrays(mesh)
    determinants = tet_determinants(coordinates, tets)
    volume = float(np.abs(determinants).sum() / 6.0)
    analytic_volume = float(binding["cad_volume_mm3"])
    areas = triangle_areas(coordinates, tris)
    region_areas = {}
    for index, area in zip(bc_indices.tolist(), areas.tolist()):
        name = names_by_index[index]
        region_areas[name] = region_areas.get(name, 0.0) + float(area)
    total_area = float(areas.sum())
    analytic_area = float(binding["cad_surface_area_mm2"])
    region_errors = {}
    region_ok = True
    for name, signature in signatures.items():
        expected_area = float(signature["cad_area_mm2"])
        rel = abs(region_areas.get(name, 0.0) - expected_area) / expected_area
        region_errors[name] = rel
        gate = 0.01 if signature.get("geometry_kind") == "plane_z" else 0.05
        region_ok &= rel <= gate
    one_sign = bool(np.all(determinants > 0) or np.all(determinants < 0))
    result.update({
        "passed": bool(
            one_sign and region_ok
            and abs(volume - analytic_volume) / analytic_volume <= 0.01
            and abs(total_area - analytic_area) / analytic_area <= 0.025
        ),
        "tetrahedra": int(len(tets)),
        "points": int(len(coordinates)),
        "volume_mm3": volume,
        "analytic_volume_mm3": analytic_volume,
        "volume_relative_error": abs(volume - analytic_volume) / analytic_volume,
        "total_surface_area_mm2": total_area,
        "analytic_surface_area_mm2": analytic_area,
        "region_areas_mm2": region_areas,
        "region_area_relative_error": region_errors,
        "determinants_one_sign": one_sign,
        "generation_wall_time_s": wall,
    })
    return result


def _tier2_graded(gmsh_reference):
    from netgen.occ import OCCGeometry

    geo = OCCGeometry(str(PLATE_STEP))
    records = _face_records(geo)
    mapping, errors = classify_faces(records, expected_areas(4.0))
    require(not errors, f"Plate binding failed: {errors}")
    region_by_index = {idx: name for name, idx in mapping.items()}
    mesh, wall = _generate_netgen(
        PLATE_STEP, region_by_index, maxh=1.8,
        face_maxh_byRegion={"bore": 0.936},
    )
    coordinates, tets, tris, bc_indices, names_by_index = _mesh_arrays(mesh)
    stats = near_far_edge_ratio(coordinates, tets)
    gmsh_ratio = float(gmsh_reference["near_far_ratio"])
    result = {
        "passed": bool(stats["ratio"] < 0.9 and gmsh_ratio < 0.9
                       and abs(stats["ratio"] - gmsh_ratio) <= 0.25),
        "netgen": stats,
        "gmsh_reference": gmsh_reference,
        "tetrahedra": int(len(tets)),
        "generation_wall_time_s": wall,
    }
    return result


def _tier3_screening(wp1_report):
    from netgen.occ import OCCGeometry

    screening = wp1_report["screening"]
    records = []
    with tempfile.TemporaryDirectory(prefix="wp3-netgen-screen-") as directory:
        root = Path(directory)
        for entry in screening:
            design = Design(float(entry["design"]["radius_mm"]),
                            float(entry["design"]["thickness_mm"]))
            record = {"status": "failed", "design": design.to_dict()}
            try:
                step = root / f"{design.name}.step"
                export_design_step(step, design)
                geo = OCCGeometry(str(step))
                face_records = _face_records(geo)
                expected = design_expected_areas(design)
                # Variable-thickness classification by centre planes.
                local_records = []
                for face_record in face_records:
                    local_records.append(face_record)
                mapping = {}
                errors = []
                centers = [r["center_mm"] for r in face_records]
                def find(predicate):
                    hits = [i for i, c in enumerate(centers) if predicate(c)]
                    return hits
                rules = {
                    "fixed_end": lambda c: abs(c[0]) <= 1e-6,
                    "load_end": lambda c: abs(c[0] - LENGTH) <= 1e-6,
                    "y_min": lambda c: abs(c[1]) <= 1e-6,
                    "y_max": lambda c: abs(c[1] - WIDTH) <= 1e-6,
                    "z_min": lambda c: abs(c[2]) <= 1e-6,
                    "z_max": lambda c: abs(c[2] - design.thickness_mm) <= 1e-6,
                    "bore": lambda c: (abs(c[0] - CENTER[0]) <= 1e-6
                                       and abs(c[1] - CENTER[1]) <= 1e-6
                                       and abs(c[2] - design.thickness_mm / 2) <= 1e-6),
                }
                for region, predicate in rules.items():
                    hits = find(predicate)
                    if len(hits) != 1:
                        errors.append(f"{region}: {len(hits)} faces")
                    else:
                        mapping[region] = hits[0]
                if errors or len(mapping) != 7:
                    raise ValueError(f"Design {design.name} binding errors: {errors}")
                region_by_index = {idx: name for name, idx in mapping.items()}
                mesh, _wall = _generate_netgen(
                    step, region_by_index, maxh=1.8,
                    face_maxh_byRegion={"bore": 0.936},
                )
                arrays = _mesh_arrays(mesh)
                skfem_mesh, binding = _skfem_binding(arrays, bc_names=arrays[4])
                result = solve_scikit(skfem_mesh, binding, design)
                record.update({
                    "status": "passed",
                    "targets": {t: float(result[t]) for t in TARGETS},
                    "tetrahedra": int(len(arrays[1])),
                })
            except Exception as error:
                record["error"] = str(error)
            records.append(record)
    agreement = screening_agreement(records, screening)
    passed = bool(
        agreement["compared"] >= 24
        and agreement["agreements"] >= 22
        and all(value is not None and value <= 0.05
                for value in agreement["median_relative_diff"].values())
    )
    return {"passed": passed, "agreement": agreement, "records": records}


def run_assessment(output, gmsh_reference_path, wp1_report_path=WP1_REPORT):
    output = Path(output)
    require((output / "report.json").exists() is False,
            "Output already contains report.json")
    output.mkdir(parents=True, exist_ok=True)
    gmsh_reference = json.loads(Path(gmsh_reference_path).read_text(encoding="utf-8"))
    wp1_report = json.loads(Path(wp1_report_path).read_text(encoding="utf-8"))
    report = {
        "status": "failed",
        "protocol": "configs/phase12_remaining_assessment.json",
        "environment": {"platform": platform.platform(),
                        "python": platform.python_version()},
        "step_sha256": hashlib.sha256(FTC_STEP.read_bytes()).hexdigest(),
        "tiers": {},
    }
    for package in ("ngsolve", "netgen-mesher", "netgen-occt"):
        try:
            metadata = importlib.metadata.metadata(package)
            report.setdefault("versions", {})[package] = {
                "version": metadata["Version"],
                "license_expression": metadata.get("License-Expression"),
            }
        except importlib.metadata.PackageNotFoundError:
            report.setdefault("versions", {})[package] = None
    report["tiers"]["T1_ftc11"] = _tier1_ftc(output)
    report["tiers"]["T2_graded_field"] = _tier2_graded(gmsh_reference)
    report["tiers"]["T3_screening"] = _tier3_screening(wp1_report)
    report["gates"] = {
        name: tier["passed"] for name, tier in report["tiers"].items()
    }
    report["status"] = "passed" if all(report["gates"].values()) else "failed"
    (output / "report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--gmsh-reference", type=Path)
    args = parser.parse_args()
    gmsh_reference = args.gmsh_reference or (args.output / "gmsh-graded-reference.json")
    try:
        report = run_assessment(args.output, gmsh_reference)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({
        "status": report["status"],
        "gates": report["gates"],
        "T1": {k: report["tiers"]["T1_ftc11"].get(k) for k in
               ("tetrahedra", "volume_relative_error", "determinants_one_sign")},
        "T2_netgen_ratio": report["tiers"]["T2_graded_field"]["netgen"]["ratio"],
        "T2_gmsh_ratio": report["tiers"]["T2_graded_field"]["gmsh_reference"]["near_far_ratio"],
        "T3_agreement": report["tiers"]["T3_screening"]["agreement"],
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
