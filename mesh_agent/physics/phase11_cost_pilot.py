"""Phase 11 adaptive cumulative-cost pilot: overhead + cap variants, paired.

Reuses the WP4 runners (run_baseline/run_adaptive) unchanged; the only
interventions are the vectorized traction-jump indicator (already in
phase11_indicator) and the size-field cap env var PHASE11_WP4_H_MAX_MM.
Protocol: configs/phase11_cost_pilot.json.
"""

import argparse
import json
import os
from pathlib import Path
import platform
import time

import meshio
import numpy as np

from .calculix import find_ccx, parse_dat
from .phase11_indicator import (
    _traction_jump_indicator_reference,
    element_stress_tensor,
    traction_jump_indicator,
)
from .phase11_reference import digest, require, write_json, write_sha256sums
from .phase11_wp4 import (
    SINGLE_CASES,
    cost_statistics,
    paired_statistics,
    run_adaptive,
    run_baseline,
)

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase11_cost_pilot.json"
WP1_REPORT = ROOT / "artifacts" / "phase11" / "v1" / "report.json"
ARCHIVED_L1 = ROOT / "artifacts" / "phase11" / "wp4-v1" / "plate-r4" / "repeat-1" / "adaptive-combined" / "L1"
TIMEOUT_S = 120


def equivalence_check():
    """Vectorized vs reference traction-jump on archived WP4 L1 data."""
    mesh_path = ARCHIVED_L1 / "mesh.msh"
    dat_path = ARCHIVED_L1 / "solver" / "job.dat"
    if not (mesh_path.is_file() and dat_path.is_file()):
        return {"status": "skipped", "detail": "archived WP4 L1 mesh/dat not present"}
    data = meshio.gmsh.read(mesh_path)
    tetrahedra = data.cells_dict["tetra"]
    stress = element_stress_tensor(parse_dat(dat_path)["stresses"], tetrahedra)
    started = time.perf_counter()
    reference, reference_summary = _traction_jump_indicator_reference(
        data.points, tetrahedra, stress
    )
    reference_s = time.perf_counter() - started
    started = time.perf_counter()
    vectorized, vectorized_summary = traction_jump_indicator(
        data.points, tetrahedra, stress
    )
    vectorized_s = time.perf_counter() - started
    scale = float(np.max(reference)) if len(reference) else 0.0
    max_rel = float(np.max(np.abs(reference - vectorized)) / scale) if scale > 0 else 0.0
    return {
        "status": "passed" if max_rel <= 1e-9 else "failed",
        "max_rel_diff": max_rel,
        "reference_time_s": reference_s,
        "vectorized_time_s": vectorized_s,
        "speedup": reference_s / vectorized_s if vectorized_s > 0 else None,
        "reference_summary": reference_summary,
        "vectorized_summary": vectorized_summary,
        "tetrahedra": int(len(tetrahedra)),
    }


def _run_variant(output, variant, reference_report, executable, timeout):
    summaries = {}
    for case in SINGLE_CASES:
        reference_summary = reference_report["cases"][case]["summary"]
        step = ROOT / "artifacts" / "phase11" / "v1" / case / "geometry.step"
        case_dir = output / variant / case
        runs = []
        for repeat in (1, 2, 3):
            if variant == "geometric":
                report = run_baseline(
                    case, repeat, case_dir, step, None, None,
                    reference_summary, executable, timeout,
                )
            else:
                report = run_adaptive(
                    case, repeat, case_dir, step, None, None,
                    reference_summary, executable, timeout,
                )
            runs.append(report)
        summaries[case] = runs
    return summaries


def run(output, wp1_report_path=WP1_REPORT, ccx=None, timeout=TIMEOUT_S):
    output = Path(output)
    require(not output.exists(), "Output directory must not exist")
    output.mkdir(parents=True)
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    reference_report = json.loads(Path(wp1_report_path).read_text(encoding="utf-8"))
    require(reference_report.get("status") == "passed", "WP1 reference report is not passing")
    executable = find_ccx(ccx)
    report = {
        "status": "failed",
        "phase": 11,
        "work_package": "WP5 adaptive cumulative-cost pilot",
        "protocol_sha256": digest(CONFIG_PATH),
        "config": config,
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "calculix": executable,
        },
    }
    started = time.perf_counter()
    try:
        report["equivalence"] = equivalence_check()
        results = {}
        original_env = os.environ.get("PHASE11_WP4_H_MAX_MM")
        try:
            for variant, cap in (("geometric", None), ("adaptive_cap10", "1.0"),
                                 ("adaptive_cap125", "1.25")):
                if cap is None:
                    os.environ.pop("PHASE11_WP4_H_MAX_MM", None)
                else:
                    os.environ["PHASE11_WP4_H_MAX_MM"] = cap
                results[variant] = _run_variant(
                    output, variant, reference_report, executable, timeout
                )
                print(f"{variant} done", flush=True)
        finally:
            if original_env is None:
                os.environ.pop("PHASE11_WP4_H_MAX_MM", None)
            else:
                os.environ["PHASE11_WP4_H_MAX_MM"] = original_env

        variants_summary = {}
        gates = {"equivalence_pass": report["equivalence"]["status"] == "passed"}
        for variant, runs_by_case in results.items():
            per_case = {}
            for case, runs in runs_by_case.items():
                successes = sum(r["accuracy_status"] == "passed" for r in runs)
                costs = [r["cost_to_pass_s"] for r in runs]
                entry = {
                    "accuracy_successes": successes,
                    "cost_to_pass_s": cost_statistics(costs),
                    "first_passing_levels": [r.get("first_passing_level") or r.get("best_level") for r in runs],
                    "passing_tetrahedra": [
                        next((rec["tetrahedra"] for rec in r["records"]
                              if rec.get("accuracy", {}).get("all_targets_met")), None)
                        for r in runs
                    ],
                }
                if variant != "geometric":
                    geo_costs = [r["cost_to_pass_s"] for r in results["geometric"][case]]
                    paired = paired_statistics(list(zip(geo_costs, costs)))
                    entry["paired_adaptive_minus_geometric_s"] = paired
                    ci = paired["ci95"]
                    cost_ok = bool(
                        paired["mean"] is not None and paired["mean"] < 0
                        and ci is not None and ci[1] < 0
                    )
                    entry["cost_gate_pass"] = cost_ok
                    entry["accuracy_gate_pass"] = successes == 3
                    gates[f"{variant}_{case}_accuracy"] = entry["accuracy_gate_pass"]
                    gates[f"{variant}_{case}_cost"] = cost_ok
                per_case[case] = entry
            variants_summary[variant] = per_case
        report["variants"] = variants_summary
        report["gates"] = gates
        passing = [
            variant for variant in ("adaptive_cap10", "adaptive_cap125")
            if all(gates.get(f"{variant}_{case}_accuracy") and gates.get(f"{variant}_{case}_cost")
                   for case in SINGLE_CASES)
        ]
        report["cost_advantage_variants"] = passing
        report["summary"] = {
            "wall_time_s": float(time.perf_counter() - started),
            "any_cost_advantage": bool(passing and gates["equivalence_pass"]),
        }
        report["status"] = "passed" if report["summary"]["any_cost_advantage"] else "failed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        write_json(output / "report.json", report)
        write_sha256sums(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ccx")
    parser.add_argument("--timeout", type=int, default=TIMEOUT_S)
    args = parser.parse_args()
    try:
        report = run(args.output, ccx=args.ccx, timeout=args.timeout)
    except (OSError, ValueError, TimeoutError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({
        "status": report["status"],
        "gates": report.get("gates"),
        "equivalence": report.get("equivalence"),
        "variants": {
            name: {
                case: {
                    "successes": entry["accuracy_successes"],
                    "mean_cost": entry["cost_to_pass_s"]["mean"],
                    "paired": entry.get("paired_adaptive_minus_geometric_s"),
                }
                for case, entry in cases.items()
            }
            for name, cases in report.get("variants", {}).items()
        },
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
