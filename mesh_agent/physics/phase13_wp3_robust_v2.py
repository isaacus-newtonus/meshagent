"""Phase 13 WP3 robust redesign under the narrowed (+/-5%) specification.

New E/traction/nu screening study at +/-5% (reuse of the WP3-full geometry
factors), multiplicative worst-case factors, full-domain screening reselection
from recorded nominal targets, and high-precision reruns of selected designs.
Protocol: configs/phase13_wp3_robust_v2.json.
"""

import argparse
import json
import math
from pathlib import Path
import platform
import time

import gmsh
import numpy as np
import skfem

from .calculix import find_ccx
from .phase11_reference import require, write_json, write_sha256sums
from .phase13_design import PROBLEM, digest, evaluate_candidate
from .phase13_sensitivity import build_candidates
from .phase13_wp3_full import (
    _run_case,
    compute_robust_factors,
    robust_evaluation,
    select_search_designs,
)

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase13_wp3_robust_v2.json"
PROTOCOL_PATH = ROOT / "docs" / "PHASE13_WP3_ROBUST_V2_PROTOCOL.md"
WP1_REPORT = ROOT / "artifacts" / "phase13" / "wp1-v1" / "report.json"
WP2_REPORT = ROOT / "artifacts" / "phase13" / "wp2-v2" / "report.json"
FULL_REPORT = ROOT / "artifacts" / "phase13" / "wp3-full-v1" / "report.json"
TARGETS = ("end_mean_ux_mm", "annulus_mean_sigma_xx_mpa")


def load_config(path=CONFIG_PATH):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    require(config["phase"] == 13 and config["work_package"] == "WP3-full",
            "Robust v2 config identity mismatch")
    return config


def compose_factors(etnu_factors, geo_factors):
    return {
        target: float(etnu_factors[target]) * float(geo_factors[target])
        for target in TARGETS
    }


def run(output, wp1_report_path=WP1_REPORT, wp2_report_path=WP2_REPORT,
        full_report_path=FULL_REPORT, ccx=None, timeout=300):
    output = Path(output)
    require(not output.exists(), "Output directory must not exist")
    output.mkdir(parents=True)
    config = load_config()
    tolerance = float(config["gates"]["scaling_relative_tolerance"])
    wp1_report = json.loads(Path(wp1_report_path).read_text(encoding="utf-8"))
    wp2_report = json.loads(Path(wp2_report_path).read_text(encoding="utf-8"))
    full_report = json.loads(Path(full_report_path).read_text(encoding="utf-8"))
    candidates = build_candidates(wp1_report, wp2_report, wp2_report_path)
    baseline_values = PROBLEM["objective"]["baseline"]
    report = {
        "status": "failed",
        "phase": 13,
        "work_package": "WP3-robust-v2",
        "protocol_sha256": digest(PROTOCOL_PATH),
        "config_sha256": digest(CONFIG_PATH),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gmsh": gmsh.__version__,
            "scikit_fem": skfem.__version__,
            "numpy": np.__version__,
            "ccx": find_ccx(ccx),
        },
        "spec": config,
        "study": [],
    }
    failures = []
    max_scaling_error = 0.0
    started = time.perf_counter()
    try:
        for candidate in candidates:
            entry = {"label": candidate.label, "design": candidate.design.to_dict(),
                     "nominal_constraints": candidate.nominal_constraints, "cases": {}}
            nominal_targets = None
            for item in config["perturbations"]["material_load_cases"]:
                material = {
                    "youngs_factor": float(item["youngs_modulus_factor"]),
                    "traction_factor": float(item["traction_factor"]),
                    "poisson_ratio": float(item["poisson_ratio"]),
                }
                record = _run_case(
                    candidate.label, item["name"], "material_load",
                    candidate.design, output / "perturbations",
                    material=material, ccx=ccx, timeout=timeout,
                )
                entry["cases"][item["name"]] = record
                if record["status"] != "passed":
                    failures.append(f"{candidate.label}/{item['name']}")
                    continue
                if item["name"] == "nominal":
                    nominal_targets = record["targets"]
                    continue
                if float(item["poisson_ratio"]) == float(PROBLEM["material"]["poisson_ratio"]):
                    require(nominal_targets is not None, "Nominal case must run first")
                    expected = {
                        "end_mean_ux_mm": float(item["traction_factor"]) / float(item["youngs_modulus_factor"]),
                        "annulus_mean_sigma_xx_mpa": float(item["traction_factor"]),
                    }
                    for target, factor_value in expected.items():
                        measured = float(record["targets"][target]) / float(nominal_targets[target])
                        error = abs(measured - factor_value) / abs(factor_value)
                        max_scaling_error = max(max_scaling_error, error)
            report["study"].append(entry)

        etnu_info = compute_robust_factors(report["study"])
        geo_factors = full_report["robust_factors"]["by_group_max_ratio"]["geometry"]
        factors = compose_factors(etnu_info["factors"], geo_factors)
        report["robust_factors"] = {
            "etnu": etnu_info,
            "geometry_reused": geo_factors,
            "composed": factors,
            "geometry_source": "artifacts/phase13/wp3-full-v1/report.json robust_factors.by_group_max_ratio.geometry",
        }
        for entry in report["study"]:
            entry["robustness_v2"] = robust_evaluation(entry["nominal_constraints"], factors)

        # Reselect from recorded WP3-full nominal screening targets.
        screening_records = full_report["search_screening"]
        selected, screening_feasible_exists = select_search_designs(
            screening_records, factors
        )
        report["search_selection"] = {
            "screening_robust_feasible_exists": screening_feasible_exists,
            "selected": [d.to_dict() for d in selected],
            "screening_source": "artifacts/phase13/wp3-full-v1/report.json search_screening (nominal targets)",
        }
        high_precision = []
        for design in selected:
            case_dir = output / "high_precision" / design.name
            candidate_report = evaluate_candidate(design, case_dir, ccx, timeout)
            robust = robust_evaluation(candidate_report["constraints"], factors)
            high_precision.append({
                "design": design.to_dict(),
                "feasible_nominal": candidate_report["feasible"],
                "constraints": candidate_report["constraints"],
                "robustness_v2": robust,
                "mass_reduction_fraction": candidate_report["mass_reduction_fraction"],
                "report": str(case_dir / "report.json"),
            })
        report["high_precision"] = high_precision
        robust_feasible = [h for h in high_precision if h["robustness_v2"]["feasible"]]
        robust_feasible.sort(key=lambda h: h["design"]["mass_g"])

        baseline_key = f"r{baseline_values['radius_mm']:g}-t{baseline_values['thickness_mm']:g}"
        baseline_constraints = wp1_report["high_precision"][baseline_key]["constraints"]
        report["baseline_robustness_v2"] = robust_evaluation(baseline_constraints, factors)
        report["physical_validation_status"] = "NOT RUN (no experimental dataset in repository)"
        report["summary"] = {
            "study_cases_planned": len(candidates) * len(config["perturbations"]["material_load_cases"]),
            "study_cases_passed": sum(
                case["status"] == "passed"
                for entry in report["study"] for case in entry["cases"].values()),
            "failures": failures,
            "max_scaling_relative_error": float(max_scaling_error),
            "scaling_passed": max_scaling_error <= tolerance,
            "robust_feasible_high_precision": [h["design"] for h in robust_feasible],
            "any_robust_feasible_candidate": bool(robust_feasible),
            "lightest_robust_mass_g": (
                float(robust_feasible[0]["design"]["mass_g"]) if robust_feasible else None),
            "baseline_mass_g": float(baseline_values["mass_g"]),
            "wall_time_s": float(time.perf_counter() - started),
        }
        require(not failures, f"Phase 13 WP3 robust-v2 failures: {failures}")
        require(max_scaling_error <= tolerance,
                f"Scaling gate failed: {max_scaling_error:.6g}")
        report["status"] = "passed"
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
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    try:
        report = run(args.output, ccx=args.ccx, timeout=args.timeout)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({
        "status": report["status"],
        "factors": report.get("robust_factors", {}).get("composed"),
        "robust_feasible": report.get("summary", {}).get("robust_feasible_high_precision"),
        "selection": report.get("search_selection"),
    }, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
