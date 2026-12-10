"""Phase 13 WP3 completion: Poisson/geometry perturbations, robust redesign search.

Extends the WP3 pilot (phase13_sensitivity) with nu and manufacturing-tolerance
perturbations, empirical worst-case factors, a full-domain robust screening
search with high-precision reruns, and an independent Kirsch annulus sanity
check. Physical experimental validation remains NOT RUN (no dataset exists in
the repository); see configs/phase13_wp3_full.json.
"""

import argparse
from contextlib import contextmanager
import json
import math
from pathlib import Path
import platform
import time

import gmsh
import numpy as np
import skfem

from . import phase13_design as design_module
from .calculix import find_ccx
from .phase13_design import (
    BAND,
    Design,
    PROBLEM,
    digest,
    evaluate_candidate,
    screen_candidate,
)
from .phase11_reference import require, write_json, write_sha256sums
from .phase13_sensitivity import build_candidates

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase13_wp3_full.json"
PROTOCOL_PATH = ROOT / "docs" / "PHASE13_WP3_FULL_PROTOCOL.md"
DEFAULT_WP1_REPORT = ROOT / "artifacts" / "phase13" / "wp1-v1" / "report.json"
DEFAULT_WP2_REPORT = ROOT / "artifacts" / "phase13" / "wp2-v2" / "report.json"

LIMITS = {item["name"]: float(item["limit"]) for item in PROBLEM["constraints"]}
TARGETS = ("end_mean_ux_mm", "annulus_mean_sigma_xx_mpa")
SEARCH_RADII_MM = (3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0)
SEARCH_THICKNESSES_MM = (4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 7.5, 8.0)
MAX_HIGH_PRECISION = 3


def load_config(path=CONFIG_PATH):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    require(config["phase"] == 13 and config["work_package"] == "WP3-full",
            "Phase 13 WP3-full config identity mismatch")
    return config


@contextmanager
def patched_constants(youngs_factor=1.0, traction_factor=1.0, poisson_ratio=None):
    original = (design_module.E, design_module.TRACTION, design_module.NU)
    design_module.E = float(original[0] * youngs_factor)
    design_module.TRACTION = float(original[1] * traction_factor)
    if poisson_ratio is not None:
        design_module.NU = float(poisson_ratio)
    try:
        yield
    finally:
        design_module.E, design_module.TRACTION, design_module.NU = original


def constants_restored(expected):
    return (design_module.E, design_module.TRACTION, design_module.NU) == expected


def compute_robust_factors(study):
    """Worst measured screening ratios per target over non-nominal cases."""
    factors = {target: 1.0 for target in TARGETS}
    worst_case = {target: None for target in TARGETS}
    groups = {}
    for candidate in study:
        nominal = candidate["cases"]["nominal"]["targets"]
        for name, case in candidate["cases"].items():
            if name == "nominal" or case["status"] != "passed":
                continue
            group = case["group"]
            groups.setdefault(group, {})
            for target in TARGETS:
                ratio = float(case["targets"][target]) / float(nominal[target])
                groups[group][target] = max(groups[group].get(target, 0.0), ratio)
                if ratio > factors[target]:
                    factors[target] = ratio
                    worst_case[target] = f"{candidate['label']}/{name}"
    return {
        "factors": factors,
        "worst_case": worst_case,
        "by_group_max_ratio": groups,
    }


def robust_evaluation(nominal_constraints, factors):
    evaluation = {}
    for name, item in nominal_constraints.items():
        robust_upper = float(item["conservative_upper_bound"]) * factors[name]
        limit = float(item["limit"])
        evaluation[name] = {
            "limit": limit,
            "nominal_conservative_upper_bound": float(item["conservative_upper_bound"]),
            "worst_case_factor": float(factors[name]),
            "robust_upper_bound": robust_upper,
            "margin": float(limit - robust_upper),
            "normalized_margin": float((limit - robust_upper) / limit),
            "feasible": robust_upper <= limit,
        }
    return {"targets": evaluation,
            "feasible": all(item["feasible"] for item in evaluation.values())}


def _screening_utilization(targets, factors):
    return max(float(targets[name]) * factors[name] / LIMITS[name] for name in TARGETS)


def select_search_designs(screening_records, factors, maximum=MAX_HIGH_PRECISION):
    """Lightest robust-screening-feasible designs, else closest to feasible."""
    usable = []
    for record in screening_records:
        if record["status"] != "passed":
            continue
        utilization = _screening_utilization(record["targets"], factors)
        design = Design(record["design"]["radius_mm"], record["design"]["thickness_mm"])
        usable.append((design, utilization))
    feasible = sorted(
        [item for item in usable if item[1] <= 1.0],
        key=lambda item: item[0].mass_g,
    )
    if feasible:
        return [design for design, _ in feasible[:maximum]], True
    closest = sorted(usable, key=lambda item: (item[1], item[0].mass_g))
    return [design for design, _ in closest[:maximum]], False


def kirsch_annulus_mean_sigma_xx(radius_mm, band_mm=BAND, far_field_mpa=None,
                                 radial_steps=400, angular_steps=720):
    """Mean Kirsch sigma_xx over the bore annulus of an infinite plate.

    The azimuthal mean of sigma_xx is identically the far-field stress, so
    this returns the far-field value; the FEM/Kirsch ratio then measures the
    finite-width elevation. Independent analytic sanity check (not a gate).
    """
    traction = float(PROBLEM["load_case"]["load_end"]["pressure_mpa"]) \
        if far_field_mpa is None else float(far_field_mpa)
    a = float(radius_mm)
    edges_r = a + (float(band_mm) * (np.arange(radial_steps) + 0.5) / radial_steps)
    theta = (np.arange(angular_steps) + 0.5) * (2 * math.pi / angular_steps)
    cos2 = np.cos(2 * theta)
    sin2 = np.sin(2 * theta)
    total = 0.0
    weight_sum = 0.0
    dr = float(band_mm) / radial_steps
    dtheta = 2 * math.pi / angular_steps
    for r in edges_r:
        ratio = a / r
        sigma_r = 0.5 * traction * (1 - ratio**2) \
            + 0.5 * traction * (1 - 4 * ratio**2 + 3 * ratio**4) * cos2
        sigma_t = 0.5 * traction * (1 + ratio**2) \
            - 0.5 * traction * (1 + 3 * ratio**4) * cos2
        tau_rt = -0.5 * traction * (1 + 2 * ratio**2 - 3 * ratio**4) * sin2
        sigma_x = 0.5 * (sigma_r + sigma_t) + 0.5 * (sigma_r - sigma_t) * cos2 \
            - tau_rt * sin2
        weights = r * dr * dtheta
        total += float(sigma_x.sum()) * weights
        weight_sum += float(angular_steps) * weights
    return total / weight_sum


def _run_case(candidate_label, case_name, group, design, output_dir,
              material=None, ccx=None, timeout=300):
    case_dir = Path(output_dir) / candidate_label / case_name
    record = {"name": case_name, "group": group, "status": "failed",
              "design": design.to_dict()}
    nominal_constants = (design_module.E, design_module.TRACTION, design_module.NU)
    try:
        if material is None:
            screening = screen_candidate(design, case_dir, ccx, timeout)
        else:
            with patched_constants(**material):
                screening = screen_candidate(design, case_dir, ccx, timeout)
        require(constants_restored(nominal_constants), "Material constants not restored")
        record.update({
            "status": "passed",
            "targets": screening["level"]["targets"],
            "mesh_sha256": screening["level"]["mesh_sha256"],
            "tetrahedra": screening["level"]["tetrahedra"],
            "integration_gates_pass": screening["integration_gates_pass"],
            "globals_restored": True,
            "mass_g": design.mass_g,
        })
    except Exception as error:
        record["error"] = str(error)
        case_dir.mkdir(parents=True, exist_ok=True)
        write_json(case_dir / "failure.json", record)
        require(constants_restored(nominal_constants),
                "Material constants not restored after failure")
    return record


def run(output, wp1_report_path=DEFAULT_WP1_REPORT, wp2_report_path=DEFAULT_WP2_REPORT,
        ccx=None, timeout=300):
    output = Path(output)
    require(not output.exists(), "Output directory must not exist")
    output.mkdir(parents=True)
    config = load_config()
    tolerance = float(config["gates"]["scaling_relative_tolerance"])
    wp1_report = json.loads(Path(wp1_report_path).read_text(encoding="utf-8"))
    wp2_report = json.loads(Path(wp2_report_path).read_text(encoding="utf-8"))
    candidates = build_candidates(wp1_report, wp2_report, wp2_report_path)
    baseline_values = PROBLEM["objective"]["baseline"]
    from .phase13_sensitivity import lightest_finalists
    wp2_lightest_mass = float(min(
        design.mass_g for design in lightest_finalists(wp2_report).values()))
    report = {
        "status": "failed",
        "phase": 13,
        "work_package": "WP3-full",
        "protocol_sha256": digest(PROTOCOL_PATH),
        "config_sha256": digest(CONFIG_PATH),
        "wp1_report_sha256": digest(wp1_report_path) if Path(wp1_report_path).is_file() else None,
        "wp2_report_sha256": digest(wp2_report_path) if Path(wp2_report_path).is_file() else None,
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
        "search_screening": [],
    }
    failures = []
    max_scaling_error = 0.0
    started = time.perf_counter()
    try:
        study_cfg = config["perturbation_study"]
        tol_r = float(study_cfg["geometry_tolerance_mm"]["radius"])
        tol_t = float(study_cfg["geometry_tolerance_mm"]["thickness"])
        for candidate in candidates:
            entry = {
                "label": candidate.label,
                "design": candidate.design.to_dict(),
                "nominal_constraints": candidate.nominal_constraints,
                "cases": {},
            }
            nominal_targets = None
            for item in study_cfg["material_load_cases"]:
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
            for item in study_cfg["geometry_cases"]:
                perturbed = None
                exclusion = None
                try:
                    perturbed = Design(
                        float(candidate.design.radius_mm + float(item["delta_radius_mm"])),
                        float(candidate.design.thickness_mm + float(item["delta_thickness_mm"])),
                    )
                except Exception as error:
                    exclusion = str(error)
                if perturbed is None:
                    entry["cases"][item["name"]] = {
                        "name": item["name"], "group": "geometry",
                        "status": "excluded_domain", "error": exclusion,
                        "design": {"radius_mm": float(candidate.design.radius_mm + float(item["delta_radius_mm"])),
                                   "thickness_mm": float(candidate.design.thickness_mm + float(item["delta_thickness_mm"]))},
                    }
                    continue
                record = _run_case(
                    candidate.label, item["name"], "geometry", perturbed,
                    output / "perturbations", ccx=ccx, timeout=timeout,
                )
                entry["cases"][item["name"]] = record
                if record["status"] != "passed":
                    failures.append(f"{candidate.label}/{item['name']}")
            report["study"].append(entry)

        factor_info = compute_robust_factors(report["study"])
        factors = factor_info["factors"]
        report["robust_factors"] = factor_info
        for entry in report["study"]:
            entry["robustness_full"] = robust_evaluation(entry["nominal_constraints"], factors)

        # Full-domain robust screening search.
        search_designs = [
            Design(radius, thickness)
            for radius in SEARCH_RADII_MM for thickness in SEARCH_THICKNESSES_MM
        ]
        for design in search_designs:
            case_dir = output / "search_screening" / design.name
            try:
                screening = screen_candidate(design, case_dir, ccx, timeout)
                record = {
                    "status": "passed", "design": design.to_dict(),
                    "targets": screening["level"]["targets"],
                    "robust_utilization": _screening_utilization(
                        screening["level"]["targets"], factors),
                }
            except Exception as error:
                record = {"status": "failed", "design": design.to_dict(), "error": str(error)}
                case_dir.mkdir(parents=True, exist_ok=True)
                write_json(case_dir / "failure.json", record)
                failures.append(f"search/{design.name}")
            report["search_screening"].append(record)

        selected, screening_feasible_exists = select_search_designs(
            report["search_screening"], factors
        )
        report["search_selection"] = {
            "screening_robust_feasible_exists": screening_feasible_exists,
            "selected": [design.to_dict() for design in selected],
        }
        high_precision = []
        for design in selected:
            case_dir = output / "high_precision" / design.name
            candidate_report = evaluate_candidate(design, case_dir, ccx, timeout)
            robust = robust_evaluation(candidate_report["constraints"], factors)
            high_precision.append({
                "design": design.to_dict(),
                "feasible_nominal": candidate_report["feasible"],
                "recommendable_nominal": candidate_report["recommendable"],
                "constraints": candidate_report["constraints"],
                "robustness_full": robust,
                "mass_reduction_vs_baseline_fraction": candidate_report["mass_reduction_fraction"],
                "report": str(case_dir / "report.json"),
            })
        report["high_precision"] = high_precision
        robust_feasible = [item for item in high_precision if item["robustness_full"]["feasible"]]
        robust_feasible.sort(key=lambda item: item["design"]["mass_g"])

        baseline_key = Design(
            float(baseline_values["radius_mm"]), float(baseline_values["thickness_mm"])).name
        baseline_constraints = wp1_report["high_precision"][baseline_key]["constraints"]
        report["baseline_robustness_full"] = robust_evaluation(baseline_constraints, factors)
        report["baseline_design"] = Design(
            float(baseline_values["radius_mm"]), float(baseline_values["thickness_mm"])).to_dict()

        kirsch = None
        if robust_feasible:
            chosen = robust_feasible[0]
        elif high_precision:
            chosen = min(high_precision, key=lambda item: item["design"]["mass_g"])
        else:
            chosen = None
        if chosen is not None:
            radius = float(chosen["design"]["radius_mm"])
            analytic = kirsch_annulus_mean_sigma_xx(radius)
            fem_value = None
            chosen_report = json.loads(
                Path(chosen["report"]).read_text(encoding="utf-8"))
            fem_value = float(chosen_report["summary"]["annulus_mean_sigma_xx_mpa"]["reference_value"])
            kirsch = {
                "radius_mm": radius,
                "kirsch_annulus_mean_sigma_xx_mpa": analytic,
                "fem_reference_annulus_mean_sigma_xx_mpa": fem_value,
                "ratio_fem_over_kirsch": fem_value / analytic,
                "role": "independent analytic sanity check (infinite plate); not a gate",
            }
        report["kirsch_check"] = kirsch
        report["summary"] = {
            "study_candidates": len(candidates),
            "study_cases_planned": len(candidates) * (
                len(study_cfg["material_load_cases"]) + len(study_cfg["geometry_cases"])),
            "study_cases_passed": sum(
                case["status"] == "passed"
                for entry in report["study"] for case in entry["cases"].values()),
            "study_cases_excluded_domain": sum(
                case["status"] == "excluded_domain"
                for entry in report["study"] for case in entry["cases"].values()),
            "failures": failures,
            "max_scaling_relative_error": float(max_scaling_error),
            "scaling_tolerance": tolerance,
            "scaling_passed": max_scaling_error <= tolerance,
            "search_designs": len(search_designs),
            "search_screening_passed": sum(
                record["status"] == "passed" for record in report["search_screening"]),
            "robust_feasible_high_precision": [item["design"] for item in robust_feasible],
            "any_robust_feasible_candidate": bool(robust_feasible),
            "lightest_robust_mass_g": (
                float(robust_feasible[0]["design"]["mass_g"]) if robust_feasible else None),
            "wp2_lightest_mass_g": wp2_lightest_mass,
            "baseline_mass_g": float(baseline_values["mass_g"]),
            "physical_validation_status": "NOT RUN (no experimental dataset in repository)",
            "wall_time_s": float(time.perf_counter() - started),
        }
        require(not failures, f"Phase 13 WP3-full failures: {failures}")
        require(max_scaling_error <= tolerance,
                f"Phase 13 WP3-full scaling gate failed: {max_scaling_error:.6g}")
        report["status"] = "passed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        write_json(output / "report.json", report)
        write_sha256sums(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New output directory")
    parser.add_argument("--wp1-report", type=Path, default=DEFAULT_WP1_REPORT)
    parser.add_argument("--wp2-report", type=Path, default=DEFAULT_WP2_REPORT)
    parser.add_argument("--ccx", help="CalculiX executable override")
    parser.add_argument("--timeout", type=float, default=300)
    args = parser.parse_args()
    try:
        report = run(args.output, args.wp1_report, args.wp2_report,
                     ccx=args.ccx, timeout=args.timeout)
    except (OSError, ValueError, TimeoutError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 13 WP3-full numerical run passed: {args.output}")
    print(json.dumps({
        "robust_factors": report["robust_factors"]["factors"],
        "robust_feasible": report["summary"]["robust_feasible_high_precision"],
        "kirsch_check": report["kirsch_check"],
    }, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
