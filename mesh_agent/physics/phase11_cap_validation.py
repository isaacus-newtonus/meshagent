"""Execution of the pre-registered case-dependent cap validation protocol.

Protocol: docs/PHASE11_CAP_PROTOCOL.md + configs/phase11_cap_validation.json
(frozen 2026-12-10 before any validation run). References for plate-r3/r5 are
generated here by the WP1 method; r4/r6/symmetric-r4 references are reused.
"""

import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import time

import gmsh
import numpy as np
import skfem

from .calculix import find_ccx
from .phase11_reference import (
    REFERENCE_SIZES_MM,
    digest,
    require,
    solve_level,
    summarize_reference,
    write_json,
    write_sha256sums,
)
from .phase11_wp4 import (
    SINGLE_CASES,
    SYMMETRIC_CASE,
    cost_statistics,
    paired_statistics,
    run_adaptive,
    run_baseline,
)
from .static_milestone import export_step
from .symmetric_static import SymmetricPlateTemplate

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase11_cap_validation.json"
PROTOCOL_PATH = ROOT / "docs" / "PHASE11_CAP_PROTOCOL.md"
WP1_REPORT = ROOT / "artifacts" / "phase11" / "v1" / "report.json"
SYMMETRIC_WP4_DIR = ROOT / "artifacts" / "phase11" / "wp4-v1" / "symmetric-r4"
TIMEOUT_S = 120
REPEATS = (1, 2, 3)


def load_config(path=CONFIG_PATH):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    require("PRE-REGISTERED" in config["status"], "Cap protocol is not in pre-registered state")
    return config


def generate_reference(case, radius, output_dir, executable, timeout):
    """WP1-method three-level reference for a new radius (protocol step)."""
    from .phase11_reference import crosscheck_scikit

    case_dir = Path(output_dir) / case
    case_dir.mkdir(parents=True, exist_ok=True)
    step = case_dir / "geometry.step"
    records = []
    crosscheck = None
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("Mesh.RandomSeed", 1)
    try:
        export_step(step, radius)
        for index, (level, size) in enumerate(REFERENCE_SIZES_MM):
            record, mesh, binding, calculix_result = solve_level(
                step, case_dir / f"{level}.msh", radius, size,
                case_dir / level, executable, timeout,
            )
            records.append(record)
            if index == 0:
                crosscheck = crosscheck_scikit(mesh, binding, radius, calculix_result)
            del mesh, binding, calculix_result
        summary = summarize_reference(records)
    except (ValueError, RuntimeError) as error:
        result = {
            "case": case, "radius_mm": radius, "status": "reference_infeasible",
            "error": str(error), "records": records, "step": str(step),
            "step_sha256": digest(step),
        }
        write_json(case_dir / "reference.json", result)
        return result
    finally:
        gmsh.finalize()
    result = {
        "case": case, "radius_mm": radius, "status": "passed",
        "step": str(step), "step_sha256": digest(step),
        "summary": summary, "records": records, "crosscheck": crosscheck,
    }
    write_json(case_dir / "reference.json", result)
    return result


def _passing_tetrahedra(report):
    for record in report["records"]:
        if record.get("accuracy", {}).get("all_targets_met"):
            return record["tetrahedra"]
    return None


def _run_case_arms(case, kind, step, reference_summary, output_dir, executable,
                   timeout, cap_values):
    case_root = Path(output_dir) / "validation" / case
    template = None
    cad_binding = None
    if kind == "symmetric-double-hole":
        template = SymmetricPlateTemplate(**json.loads(
            (SYMMETRIC_WP4_DIR / "design.json").read_text(encoding="utf-8")))
        cad_binding = json.loads(
            (SYMMETRIC_WP4_DIR / "cad-binding.json").read_text(encoding="utf-8"))
    results = {}
    # Geometric baseline (paired comparator).
    geo_runs = []
    for repeat in REPEATS:
        case_dir = case_root / "geometric"
        case_dir.mkdir(parents=True, exist_ok=True)
        if kind == "symmetric-double-hole":
            for name in ("design.json", "cad-binding.json"):
                shutil.copyfile(SYMMETRIC_WP4_DIR / name, case_dir / name)
        geo_runs.append(run_baseline(
            case, repeat, case_dir, step, template, cad_binding,
            reference_summary, executable, timeout,
        ))
    results["geometric"] = geo_runs
    original_env = os.environ.get("PHASE11_WP4_H_MAX_MM")
    try:
        for cap in cap_values:
            os.environ["PHASE11_WP4_H_MAX_MM"] = str(cap)
            label = f"cap{cap:g}"
            runs = []
            for repeat in REPEATS:
                case_dir = case_root / label
                case_dir.mkdir(parents=True, exist_ok=True)
                if kind == "symmetric-double-hole":
                    for name in ("design.json", "cad-binding.json"):
                        shutil.copyfile(SYMMETRIC_WP4_DIR / name, case_dir / name)
                runs.append(run_adaptive(
                    case, repeat, case_dir, step, template, cad_binding,
                    reference_summary, executable, timeout,
                ))
            results[label] = runs
    finally:
        if original_env is None:
            os.environ.pop("PHASE11_WP4_H_MAX_MM", None)
        else:
            os.environ["PHASE11_WP4_H_MAX_MM"] = original_env
    return results


def _arm_summary(runs):
    costs = [run["cost_to_pass_s"] for run in runs]
    return {
        "accuracy_successes": sum(r["accuracy_status"] == "passed" for r in runs),
        "cost_to_pass_s": cost_statistics(costs),
        "first_passing_levels": [r.get("first_passing_level") or r.get("best_level") for r in runs],
        "passing_tetrahedra": [_passing_tetrahedra(r) for r in runs],
        "runs": [
            {"repeat": r["repeat"], "accuracy_status": r["accuracy_status"],
             "cost_to_pass_s": r["cost_to_pass_s"]}
            for r in runs
        ],
    }


def run(output, wp1_report_path=WP1_REPORT, ccx=None, timeout=TIMEOUT_S,
        config_path=CONFIG_PATH):
    output = Path(output)
    require(not output.exists(), "Output directory must not exist")
    output.mkdir(parents=True)
    config = load_config(config_path)
    protocol_path = PROTOCOL_PATH if Path(config_path) == CONFIG_PATH else (
        ROOT / "docs" / "PHASE11_CAP_V2_PROTOCOL.md")
    executable = find_ccx(ccx)
    wp1_report = json.loads(Path(wp1_report_path).read_text(encoding="utf-8"))
    symmetric_reference = json.loads(
        (SYMMETRIC_WP4_DIR / "reference" / "report.json").read_text(encoding="utf-8"))
    report = {
        "status": "failed",
        "phase": 11,
        "work_package": "WP6 case-dependent cap validation",
        "protocol_sha256": digest(protocol_path),
        "config_sha256": digest(config_path),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gmsh": gmsh.__version__,
            "scikit_fem": skfem.__version__,
            "numpy": np.__version__,
            "calculix": executable,
        },
        "references": {},
        "cases": {},
    }
    started = time.perf_counter()
    try:
        # References: reuse where frozen, generate for plate-r3/r5.
        summaries = {}
        steps = {}
        for case_cfg in config["cases"]:
            case = case_cfg["case"]
            radius = float(case_cfg["radius_mm"])
            kind = case_cfg["kind"]
            if case in SINGLE_CASES:
                summary = wp1_report["cases"][case]["summary"]
                steps[case] = ROOT / "artifacts" / "phase11" / "v1" / case / "geometry.step"
                report["references"][case] = {
                    "source": "WP1 archived summary",
                    "step_sha256": digest(steps[case]),
                    "summary": summary,
                }
                summaries[case] = summary
            elif case == SYMMETRIC_CASE:
                summary = symmetric_reference["summary"]
                steps[case] = SYMMETRIC_WP4_DIR / "geometry.step"
                report["references"][case] = {
                    "source": "WP4 symmetric reference summary (reused)",
                    "step_sha256": digest(steps[case]),
                    "summary": summary,
                }
                summaries[case] = summary
            else:
                generated = generate_reference(
                    case, radius, output / "references", executable, timeout
                )
                report["references"][case] = generated
                if generated["status"] == "passed":
                    summaries[case] = generated["summary"]
                    steps[case] = Path(generated["step"])
                print(f"reference {case}: {generated['status']}", flush=True)

        rule_table = config["rule_under_test"]["table"]
        gated_cases = []
        for case_cfg in config["cases"]:
            case = case_cfg["case"]
            if case not in summaries:
                report["cases"][case] = {
                    "status": "reference_infeasible_excluded",
                    "reference": report["references"][case].get("status"),
                }
                continue
            gated_cases.append(case)
            caps = (config["arms"]["adaptive_caps_symmetric_mm"]
                    if case_cfg["kind"] == "symmetric-double-hole"
                    else config["arms"]["adaptive_caps_single_hole_mm"])
            arm_results = _run_case_arms(
                case, case_cfg["kind"], steps[case], summaries[case],
                output, executable, timeout, caps,
            )
            arms = {}
            for label, runs in arm_results.items():
                arms[label] = _arm_summary(runs)
            geo_costs = [r["cost_to_pass_s"] for r in arm_results["geometric"]]
            for label, runs in arm_results.items():
                if label == "geometric":
                    continue
                paired = paired_statistics(
                    list(zip(geo_costs, [r["cost_to_pass_s"] for r in runs]))
                )
                arms[label]["paired_vs_geometric"] = paired
            rule_cap = float(rule_table[case])
            rule_label = f"cap{rule_cap:g}"
            rule_arm = arms.get(rule_label, {})
            paired = rule_arm.get("paired_vs_geometric") or {}
            ci = paired.get("ci95")
            primary_pass = bool(
                rule_arm.get("accuracy_successes") == 3
                and paired.get("mean") is not None and paired["mean"] < 0
                and ci is not None and ci[1] < 0
            )
            report["cases"][case] = {
                "status": "passed" if primary_pass else "failed",
                "rule_cap_mm": rule_cap,
                "rule_primary_gate_pass": primary_pass,
                "arms": arms,
            }
            print(f"{case} rule cap={rule_cap:g}: primary_pass={primary_pass}", flush=True)

        adopted = bool(gated_cases) and all(
            report["cases"][case]["rule_primary_gate_pass"] for case in gated_cases
        )
        report["summary"] = {
            "gated_cases": gated_cases,
            "excluded_cases": [c["case"] for c in config["cases"] if c["case"] not in gated_cases],
            "rule_adopted": adopted,
            "wall_time_s": float(time.perf_counter() - started),
        }
        report["status"] = "passed" if adopted else "failed"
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
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--ccx")
    parser.add_argument("--timeout", type=int, default=TIMEOUT_S)
    args = parser.parse_args()
    try:
        report = run(args.output, ccx=args.ccx, timeout=args.timeout,
                     config_path=args.config)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({
        "status": report["status"],
        "summary": report.get("summary"),
        "cases": {
            case: {
                "rule_cap_mm": entry.get("rule_cap_mm"),
                "rule_primary_gate_pass": entry.get("rule_primary_gate_pass"),
            }
            for case, entry in report.get("cases", {}).items()
        },
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
