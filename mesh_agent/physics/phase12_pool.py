"""External CAD pool admission batch (FTC-07/08/09, CTC-01) dual-backend runs.

Per-case procedure frozen in configs/phase12_pool.json: Gmsh uniform mesh
(size descent on meshing failure), Netgen pilot count, cube-root matched
final maxh, then the FTC-06 chains (scikit targets + CalculiX) on both.
Runs under the isolated NGSolve venv (gmsh + netgen both present).
"""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import time

from . import phase12_ftc06 as ftc06
from .calculix import find_ccx
from .phase11_reference import require, write_json, write_sha256sums
from .phase12_backend_probe import _mesh_arrays
from .phase12_migration import _face_records
from .phase12_remaining import _face_bbox, _generate_netgen

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase12_pool.json"
EXAMPLES_DIR = ROOT / "examples" / "external" / "nist"
TARGETS = ("load_mean_uz_mm", "max_displacement_mm")


def load_signatures(case_cfg):
    signatures = {}
    for name in ("support", "load"):
        item = case_cfg["semantics_frozen"][name]
        signatures[name] = {
            "cad_area_mm2": float(item["area_mm2"]),
            "center_mm": [float(v) for v in item["center_mm"]],
            "bounding_box_mm": [float(v) for v in item["bounding_box_mm"]],
            "geometry_kind": "plane_z",
        }
    return signatures


def _classifications(step_path, signatures):
    from netgen.occ import OCCGeometry

    geo = OCCGeometry(str(step_path))
    records = _face_records(geo)
    for record, face in zip(records, geo.faces):
        record["bounding_box"] = _face_bbox(face)
    mapping = ftc06.classify_support_load(records, signatures)
    region_by_index = {i: "other" for i in range(len(records))}
    for name, index in mapping.items():
        region_by_index[index] = name
    return mapping, region_by_index, len(records)


def _run_case(case_cfg, case_output, executable, timeout):
    step_path = EXAMPLES_DIR / case_cfg["file"]
    require(hashlib.sha256(step_path.read_bytes()).hexdigest() == case_cfg["file_sha256"],
            f"{case_cfg['file']} hash mismatch")
    provenance = json.loads((EXAMPLES_DIR / f"provenance-{case_cfg['case_id'].split('-')[1]}.json").read_text(encoding="utf-8")) \
        if (EXAMPLES_DIR / f"provenance-{case_cfg['case_id'].split('-')[1]}.json").is_file() else None
    signatures = load_signatures(case_cfg)
    ftc06.STEP_PATH = step_path
    attempts = []
    gmsh_result = None
    size = float(case_cfg["initial_gmsh_size_mm"])
    for attempt in range(3):
        try:
            gmsh_result = ftc06._gmsh_chain(
                case_output / "gmsh" / f"size{size:g}", signatures, executable,
                timeout, size_mm=size,
            )
            attempts.append({"size_mm": size, "status": "passed"})
            break
        except Exception as error:
            attempts.append({"size_mm": size, "status": "failed", "error": str(error)[:300]})
            size = round(size * 0.7, 2)
    require(gmsh_result is not None, f"Gmsh meshing failed for {case_cfg['file']}: {attempts}")
    mapping, region_by_index, face_count = _classifications(step_path, signatures)
    pilot_mesh, _wall = _generate_netgen(step_path, region_by_index, maxh=size)
    _coords, pilot_tets, _tris, _bc, _names = _mesh_arrays(pilot_mesh)
    gmsh_count = int(gmsh_result["tetrahedra"])
    pilot_count = int(len(pilot_tets))
    final_maxh = round(size * (pilot_count / gmsh_count) ** (1.0 / 3.0), 1)
    netgen_result = ftc06._netgen_chain(
        case_output / "netgen", signatures, executable, timeout, maxh_mm=final_maxh)
    analytic_volume = float(case_cfg["geometry_reference"]["volume_mm3"])
    analytic_area = float(case_cfg["geometry_reference"]["surface_area_mm2"])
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
    passed = bool(
        gmsh_result["determinants_one_sign"] and netgen_result["determinants_one_sign"]
        and volume_errors["gmsh"] <= 0.01 and volume_errors["netgen"] <= 0.01
        and all(v <= 0.05 for v in diffs["scikit_targets"].values())
        and all(v <= 0.05 for v in diffs["calculix_targets"].values())
    )
    return {
        "passed": passed,
        "gmsh_size_attempts": attempts,
        "gmsh_size_mm": size,
        "gmsh_tetrahedra": gmsh_count,
        "netgen_pilot_tetrahedra": pilot_count,
        "netgen_final_maxh_mm": final_maxh,
        "netgen_tetrahedra": int(netgen_result["tetrahedra"]),
        "mapping": mapping,
        "face_count": face_count,
        "volume_relative_errors": volume_errors,
        "target_diffs_vs_gmsh": diffs,
        "gmsh_targets": gmsh_result["scikit_targets"],
        "netgen_targets": netgen_result["scikit_targets"],
        "generation_wall_time_s": {
            "gmsh": gmsh_result["generation_wall_time_s"],
            "netgen": netgen_result["generation_wall_time_s"],
        },
    }


def run(output_dir, ccx=None, timeout=900):
    output_dir = Path(output_dir)
    require(not output_dir.exists(), "Output directory must not exist")
    output_dir.mkdir(parents=True)
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    executable = find_ccx(ccx)
    report = {
        "status": "failed",
        "phase": 12,
        "work_package": "External CAD pool admission batch",
        "protocol_sha256": hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest(),
        "environment": {"platform": platform.platform(),
                        "python": platform.python_version(),
                        "calculix": executable},
        "cases": {},
    }
    started = time.perf_counter()
    try:
        for case_key, case_cfg in config["cases"].items():
            case_cfg = {**case_cfg, "case_id": f"nist-{case_key}-ap203-geometry-only"}
            try:
                result = _run_case(case_cfg, output_dir / case_key, executable, timeout)
            except Exception as error:
                result = {"passed": False, "error": str(error)}
            report["cases"][case_key] = result
            print(f"{case_key}: passed={result['passed']}", flush=True)
        report["summary"] = {
            "cases": list(report["cases"]),
            "passed_cases": [k for k, v in report["cases"].items() if v["passed"]],
            "wall_time_s": float(time.perf_counter() - started),
        }
        report["status"] = "passed" if all(
            c["passed"] for c in report["cases"].values()) else "failed"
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
        "summary": report.get("summary"),
        "cases": {
            k: {"passed": v["passed"],
                "diffs": v.get("target_diffs_vs_gmsh"),
                "gmsh_size": v.get("gmsh_size_mm"),
                "netgen_maxh": v.get("netgen_final_maxh_mm")}
            for k, v in report.get("cases", {}).items()
        },
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
