"""Tier B2: NIST FTC-10 admission + dual-backend smoke at matched resolution.

Reuses the FTC-06 chains (phase12_ftc06) with this case's STEP/signatures.
Matched-resolution procedure (frozen in configs/phase12_ftc10.json): Gmsh at
5.0 mm, Netgen pilot at maxh 5.0, final Netgen maxh scaled by cube root of
the count ratio. Runs under the isolated NGSolve venv (gmsh also present).
"""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import time

import numpy as np

from . import phase12_ftc06 as ftc06
from .calculix import find_ccx
from .phase11_reference import require, write_json, write_sha256sums
from .phase12_backend_probe import _mesh_arrays
from .phase12_migration import _face_records
from .phase12_remaining import _face_bbox, _generate_netgen

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase12_ftc10.json"
STEP_PATH = ROOT / "examples" / "external" / "nist" / "nist_ftc_10_asme1_rb.stp"
PROVENANCE_PATH = ROOT / "examples" / "external" / "nist" / "provenance-ftc10.json"
TARGETS = ("load_mean_uz_mm", "max_displacement_mm")


def load_signatures(config):
    semantics = config["case"]["semantics_frozen"]
    signatures = {}
    for name in ("support", "load"):
        item = semantics[name]
        signatures[name] = {
            "cad_area_mm2": float(item["area_mm2"]),
            "center_mm": [float(v) for v in item["center_mm"]],
            "bounding_box_mm": [float(v) for v in item["bounding_box_mm"]],
            "geometry_kind": "plane_z",
        }
    return signatures


def _classifications(signatures):
    from netgen.occ import OCCGeometry

    geo = OCCGeometry(str(STEP_PATH))
    records = _face_records(geo)
    for record, face in zip(records, geo.faces):
        record["bounding_box"] = _face_bbox(face)
    mapping = ftc06.classify_support_load(records, signatures)
    region_by_index = {i: "other" for i in range(len(records))}
    for name, index in mapping.items():
        region_by_index[index] = name
    return mapping, region_by_index, len(records)


def run(output_dir, ccx=None, timeout=900):
    output_dir = Path(output_dir)
    require(not output_dir.exists(), "Output directory must not exist")
    output_dir.mkdir(parents=True)
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    provenance = json.loads(PROVENANCE_PATH.read_text(encoding="utf-8"))
    require(provenance["file_sha256"] == hashlib.sha256(STEP_PATH.read_bytes()).hexdigest(),
            "FTC-10 STEP hash mismatch vs provenance")
    signatures = load_signatures(config)
    ftc06.STEP_PATH = STEP_PATH
    executable = find_ccx(ccx)
    report = {
        "status": "failed",
        "phase": 12,
        "work_package": "FTC-10 admission + dual-backend smoke (matched resolution)",
        "protocol_sha256": hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest(),
        "provenance": provenance,
        "environment": {"platform": platform.platform(),
                        "python": platform.python_version(),
                        "calculix": executable},
        "signatures": signatures,
    }
    started = time.perf_counter()
    try:
        gmsh_result = ftc06._gmsh_chain(
            output_dir / "gmsh", signatures, executable, timeout, size_mm=3.0)
        mapping, region_by_index, face_count = _classifications(signatures)
        pilot_mesh, _wall = _generate_netgen(
            STEP_PATH, region_by_index, maxh=3.0)
        _coords, pilot_tets, _tris, _bc, _names = _mesh_arrays(pilot_mesh)
        gmsh_count = int(gmsh_result["tetrahedra"])
        pilot_count = int(len(pilot_tets))
        final_maxh = round(3.0 * (pilot_count / gmsh_count) ** (1.0 / 3.0), 1)
        netgen_result = ftc06._netgen_chain(
            output_dir / "netgen", signatures, executable, timeout,
            maxh_mm=final_maxh)
        analytic_volume = float(provenance["geometry_reference"]["volume_mm3"])
        diffs = {}
        for chain in ("scikit_targets", "calculix_targets"):
            diffs[chain] = {
                t: abs(float(netgen_result[chain][t]) - float(gmsh_result[chain][t]))
                / abs(float(gmsh_result[chain][t]))
                for t in TARGETS
            }
        volume_errors = {
            "gmsh": abs(gmsh_result["volume_mm3"] - analytic_volume) / analytic_volume,
            "netgen": abs(netgen_result["volume_mm3"] - analytic_volume) / analytic_volume,
        }
        report.update({
            "gmsh": gmsh_result,
            "netgen": netgen_result,
            "mapping": mapping,
            "face_count": face_count,
            "matched_resolution": {
                "gmsh_size_mm": 3.0,
                "gmsh_tetrahedra": gmsh_count,
                "netgen_pilot_maxh_mm": 3.0,
                "netgen_pilot_tetrahedra": pilot_count,
                "netgen_final_maxh_mm": final_maxh,
                "netgen_final_tetrahedra": int(netgen_result["tetrahedra"]),
            },
            "comparison": {
                "target_diffs_vs_gmsh": diffs,
                "volume_relative_errors": volume_errors,
            },
        })
        report["gates"] = {
            "both_backends_valid_meshes": bool(
                gmsh_result["determinants_one_sign"]
                and netgen_result["determinants_one_sign"]
                and volume_errors["gmsh"] <= 0.01
                and volume_errors["netgen"] <= 0.01
            ),
            "scikit_targets_within_5pct": all(v <= 0.05 for v in diffs["scikit_targets"].values()),
            "calculix_targets_within_5pct": all(v <= 0.05 for v in diffs["calculix_targets"].values()),
        }
        report["summary"] = {"wall_time_s": float(time.perf_counter() - started)}
        report["status"] = "passed" if all(report["gates"].values()) else "failed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        if output_dir.exists():
            write_json(output_dir / "report.json", report)
            write_sha256sums(output_dir)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ccx")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    try:
        report = run(args.output, ccx=args.ccx, timeout=args.timeout)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({
        "status": report["status"],
        "gates": report.get("gates"),
        "matched_resolution": report.get("matched_resolution"),
        "diffs": report.get("comparison", {}).get("target_diffs_vs_gmsh"),
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
