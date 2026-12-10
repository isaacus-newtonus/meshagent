"""Phase 12 FTC-11 Netgen solve-chain comparison (scikit targets + CalculiX).

Reuses the Phase 12 external chain (solve_scikit / write_calculix_input /
extract_calculix_results / compare_solvers) on a Netgen-generated FTC-11 mesh.
Protocol: configs/phase12_ftc_solve.json. Runs in the isolated NGSolve venv.
"""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import time

import meshio
import numpy as np
import skfem

from .calculix import find_ccx, run_ccx
from .phase11_reference import require, write_json, write_sha256sums
from .phase12_backend_probe import _mesh_arrays, tet_determinants, triangle_areas
from .phase12_external import (
    REGIONS,
    compare_solvers,
    extract_calculix_results,
    solve_scikit,
    validate_calculix_input,
    write_calculix_input,
)
from .phase12_migration import _face_records, _skfem_binding
from .phase12_remaining import _face_bbox, _generate_netgen, classify_ftc_faces

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase12_ftc_solve.json"
FTC_STEP = ROOT / "examples" / "external" / "nist" / "nist_ftc_11_asme1_rb.stp"
FTC_BINDING = ROOT / "artifacts" / "phase12" / "external-nist-ftc11-v1" / "cad-binding.json"
GMSH_REPORT = ROOT / "artifacts" / "phase12" / "external-nist-ftc11-v1" / "report.json"
TARGETS = ("load_mean_uz_mm", "max_displacement_mm")
SAME_SIZE_GATE = 0.05


def _ftc_mesh_and_binding():
    from netgen.occ import OCCGeometry

    signatures = json.loads(FTC_BINDING.read_text(encoding="utf-8"))["regions"]
    geo = OCCGeometry(str(FTC_STEP))
    records = _face_records(geo)
    for record, face in zip(records, geo.faces):
        record["bounding_box"] = _face_bbox(face)
    mapping, errors = classify_ftc_faces(records, signatures)
    require(not errors, f"FTC binding failed: {errors}")
    region_by_index = {idx: name for name, idx in mapping.items()}
    mesh, wall = _generate_netgen(
        FTC_STEP, region_by_index, maxh=1.2,
        face_maxh_byRegion={"outer_torus": 0.6, "inner_torus": 0.6},
    )
    arrays = _mesh_arrays(mesh)
    coordinates, tets, tris, bc_indices, names_by_index = arrays
    skfem_mesh, binding = _skfem_binding(arrays, bc_names=names_by_index)
    areas = triangle_areas(coordinates, tris)
    for index, name in names_by_index.items():
        binding[name]["mesh_area_mm2"] = float(areas[bc_indices == index].sum())
    return {
        "mapping": mapping,
        "mesh_arrays": arrays,
        "skfem_mesh": skfem_mesh,
        "binding": binding,
        "generation_wall_time_s": wall,
    }


def _meshio_data(coordinates, tets, tris, bc_indices, names_by_index):
    region_tags = {}
    tags_tri = np.empty(len(tris), dtype=int)
    for offset, name in enumerate(REGIONS):
        tag = offset + 2
        region_tags[name] = tag
        for index, bc_name in names_by_index.items():
            if bc_name == name:
                tags_tri[bc_indices == index] = tag
    field_data = {"solid": np.array([1, 3])}
    for name, tag in region_tags.items():
        field_data[name] = np.array([tag, 2])
    tets_arr = np.asarray(tets)
    determinants = tet_determinants(coordinates, tets_arr)
    flipped = bool(np.median(determinants) < 0)
    if flipped:
        tets_arr = tets_arr[:, [0, 2, 1, 3]]
    data = meshio.Mesh(
        points=np.asarray(coordinates, dtype=float),
        cells=[("tetra", tets_arr), ("triangle", np.asarray(tris))],
        cell_data={"gmsh:physical": [np.ones(len(tets_arr), dtype=int), tags_tri]},
        field_data=field_data,
    )
    return data, flipped


def run_assessment(output, gmsh_report_path=GMSH_REPORT, ccx=None, timeout=600):
    output = Path(output)
    require(not output.exists(), "Output directory must not exist")
    output.mkdir(parents=True)
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    gmsh_report = json.loads(Path(gmsh_report_path).read_text(encoding="utf-8"))
    gmsh_scikit = gmsh_report["scikit_result"]
    gmsh_ccx = gmsh_report["calculix_result"]
    report = {
        "status": "failed",
        "phase": 12,
        "work_package": "FTC-11 Netgen solve-chain comparison",
        "protocol_sha256": hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest(),
        "config": config,
        "environment": {"platform": platform.platform(),
                        "python": platform.python_version(),
                        "scikit_fem": skfem.__version__,
                        "calculix": find_ccx(ccx)},
        "gmsh_reference": {
            "scikit_targets": {t: gmsh_scikit[t] for t in TARGETS},
            "calculix_targets": {t: gmsh_ccx[t] for t in TARGETS},
            "tetrahedra": gmsh_scikit["tetrahedra"],
        },
        "tiers": {},
    }
    try:
        first = _ftc_mesh_and_binding()
        coordinates, tets, tris, bc_indices, names_by_index = first["mesh_arrays"]
        determinants = tet_determinants(coordinates, tets)
        volume1 = float(np.abs(determinants).sum() / 6.0)
        second = _ftc_mesh_and_binding()
        coordinates2, tets2, tris2, _, _ = second["mesh_arrays"]
        dets2 = tet_determinants(coordinates2, tets2)
        volume2 = float(np.abs(dets2).sum() / 6.0)
        report["tiers"]["S1_mesh_determinism"] = {
            "passed": bool(
                len(coordinates2) == len(coordinates) and len(tets2) == len(tets)
                and len(tris2) == len(tris)
                and abs(volume2 - volume1) / volume1 <= 1e-9
            ),
            "counts_run1": [int(len(coordinates)), int(len(tets)), int(len(tris))],
            "counts_run2": [int(len(coordinates2)), int(len(tets2)), int(len(tris2))],
            "volumes_mm3": [volume1, volume2],
            "generation_wall_time_s": first["generation_wall_time_s"],
            "mapping": first["mapping"],
        }
        del second

        scikit_result, _nodal = solve_scikit(first["skfem_mesh"], first["binding"])
        diffs = {
            t: abs(float(scikit_result[t]) - float(gmsh_scikit[t])) / abs(float(gmsh_scikit[t]))
            for t in TARGETS
        }
        report["tiers"]["S2_scikit_targets"] = {
            "passed": all(value <= SAME_SIZE_GATE for value in diffs.values()),
            "netgen_targets": {t: float(scikit_result[t]) for t in TARGETS},
            "relative_diffs_vs_gmsh": diffs,
            "gate": SAME_SIZE_GATE,
            "tetrahedra": int(len(tets)),
            "scikit_result": scikit_result,
        }

        data, flipped = _meshio_data(coordinates, tets, tris, bc_indices, names_by_index)
        workdir = output / "calculix"
        workdir.mkdir(parents=True)
        input_path = workdir / "job.inp"
        metadata = write_calculix_input(data, input_path)
        metadata["input_validation"] = validate_calculix_input(
            input_path, metadata["applied_force_n"]
        )
        dat_path, _ = run_ccx(input_path, workdir, find_ccx(ccx), timeout)
        ccx_result, _disp = extract_calculix_results(data, dat_path)
        try:
            crossed = compare_solvers(scikit_result, ccx_result)
            cross_passed = True
        except ValueError as error:
            crossed = {"status": "failed", "error": str(error)}
            cross_passed = False
        ccx_diffs = {
            t: abs(float(ccx_result[t]) - float(gmsh_ccx[t])) / abs(float(gmsh_ccx[t]))
            for t in TARGETS
        }
        report["tiers"]["S3_calculix_chain"] = {
            "passed": bool(cross_passed and all(v <= SAME_SIZE_GATE for v in ccx_diffs.values())),
            "tetrahedra_orientation_flipped": flipped,
            "ccx_targets": {t: float(ccx_result[t]) for t in TARGETS},
            "relative_diffs_vs_gmsh_ccx": ccx_diffs,
            "cross_solver": crossed,
            "input_metadata": metadata,
            "ccx_result": ccx_result,
        }
        report["gates"] = {
            name: tier["passed"] for name, tier in report["tiers"].items()
        }
        report["status"] = "passed" if all(report["gates"].values()) else "failed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        if output.exists():
            write_json(output / "report.json", report)
            write_sha256sums(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ccx")
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()
    try:
        report = run_assessment(args.output, ccx=args.ccx, timeout=args.timeout)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({
        "status": report["status"],
        "gates": report.get("gates"),
        "S2": report.get("tiers", {}).get("S2_scikit_targets", {}).get("relative_diffs_vs_gmsh"),
        "S3_cross": report.get("tiers", {}).get("S3_calculix_chain", {}).get("cross_solver"),
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
