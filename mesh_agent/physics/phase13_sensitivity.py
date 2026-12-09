"""Phase 13 WP3 pilot: material/load sensitivity of WP1-WP2 candidates."""

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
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
from .phase13_design import Design, digest, screen_candidate
from .phase11_reference import require, write_json, write_sha256sums

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase13_wp3_sensitivity.json"
PROTOCOL_PATH = ROOT / "docs" / "PHASE13_WP3_PROTOCOL.md"
DEFAULT_WP1_REPORT = ROOT / "artifacts" / "phase13" / "wp1-v1" / "report.json"
DEFAULT_WP2_REPORT = ROOT / "artifacts" / "phase13" / "wp2-v2" / "report.json"


def load_config(path=CONFIG_PATH):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    require(config["phase"] == 13 and config["work_package"] == "WP3",
            "Phase 13 WP3 config identity mismatch")
    return config


@dataclass(frozen=True)
class Perturbation:
    name: str
    youngs_modulus_factor: float
    traction_factor: float

    def __post_init__(self):
        for value in (self.youngs_modulus_factor, self.traction_factor):
            require(type(value) in (int, float) and math.isfinite(value) and value > 0,
                    f"Invalid perturbation factor in {self.name}: {value!r}")
        require(bool(self.name), "Perturbation name must not be empty")

    @property
    def displacement_factor(self):
        return float(self.traction_factor / self.youngs_modulus_factor)

    @property
    def stress_factor(self):
        return float(self.traction_factor)

    def to_dict(self):
        return {"name": self.name,
                "youngs_modulus_factor": float(self.youngs_modulus_factor),
                "traction_factor": float(self.traction_factor),
                "theoretical_displacement_factor": self.displacement_factor,
                "theoretical_stress_factor": self.stress_factor}


@dataclass(frozen=True)
class Candidate:
    label: str
    design: Design
    nominal_constraints: dict

    def to_dict(self):
        return {"label": self.label, "design": self.design.to_dict(),
                "nominal_constraints": self.nominal_constraints}


def default_perturbations(config):
    return [Perturbation(item["name"], float(item["youngs_modulus_factor"]),
                         float(item["traction_factor"]))
            for item in config["perturbations"]]


@contextmanager
def patched_material_load(perturbation):
    original_e = design_module.E
    original_traction = design_module.TRACTION
    design_module.E = float(original_e * perturbation.youngs_modulus_factor)
    design_module.TRACTION = float(original_traction * perturbation.traction_factor)
    try:
        yield
    finally:
        design_module.E = original_e
        design_module.TRACTION = original_traction


def lightest_finalists(wp2_report):
    selected = {}
    for strategy, payload in wp2_report["strategies"].items():
        finalists = []
        for repeat in payload["repeats"]:
            metrics = repeat["metrics"]
            if metrics.get("finalist_high_precision_status") != "passed":
                continue
            if not metrics.get("finalist_feasible"):
                continue
            design = metrics["finalist_design"]
            finalists.append((float(design["mass_g"]),
                              -float(metrics.get("finalist_minimum_normalized_margin", 0.0)),
                              float(design["radius_mm"]), float(design["thickness_mm"])))
        require(finalists, f"WP2 strategy {strategy} has no feasible finalist")
        _, _, radius, thickness = min(finalists)
        selected[strategy] = Design(radius, thickness)
    return selected


def _wp2_candidate_constraints(design, wp2_report_path):
    path = Path(wp2_report_path).resolve().parent / "high_precision" / design.name / "report.json"
    require(path.is_file(), f"WP2 high-precision candidate report is missing: {path}")
    report = json.loads(path.read_text(encoding="utf-8"))
    require(report.get("status") == "passed" and report.get("feasible") is True,
            f"WP2 candidate {design.name} is not a passed feasible rerun")
    return report["constraints"]


def build_candidates(wp1_report, wp2_report, wp2_report_path):
    candidates = []
    seen = set()

    def add(label, design, constraints):
        key = (design.radius_mm, design.thickness_mm)
        if key in seen:
            return
        seen.add(key)
        candidates.append(Candidate(label, design, constraints))

    for strategy, design in lightest_finalists(wp2_report).items():
        add(strategy, design, _wp2_candidate_constraints(design, wp2_report_path))
    recommendation = dict(wp1_report.get("recommendation") or {})
    require(recommendation.get("status") == "passed" and recommendation.get("recommendable"),
            "WP1 report has no recommendable candidate")
    values = recommendation["design"]
    add("wp1_recommendation",
        Design(float(values["radius_mm"]), float(values["thickness_mm"])),
        recommendation["constraints"])
    require(candidates, "Phase 13 WP3 pilot requires at least one candidate")
    return candidates


def robust_evaluation(nominal_constraints, config):
    rule = config["robustness_rule"]
    multipliers = {
        "end_mean_ux_mm": float(rule["displacement_multiplier"]),
        "annulus_mean_sigma_xx_mpa": float(rule["stress_multiplier"]),
    }
    evaluation = {}
    for name, item in nominal_constraints.items():
        require(name in multipliers, f"Unexpected robustness target: {name}")
        robust_upper = float(item["conservative_upper_bound"]) * multipliers[name]
        limit = float(item["limit"])
        evaluation[name] = {
            "limit": limit,
            "nominal_conservative_upper_bound": float(item["conservative_upper_bound"]),
            "worst_case_multiplier": multipliers[name],
            "robust_upper_bound": robust_upper,
            "margin": float(limit - robust_upper),
            "normalized_margin": float((limit - robust_upper) / limit),
            "feasible": robust_upper <= limit,
        }
    return {"targets": evaluation,
            "feasible": all(item["feasible"] for item in evaluation.values())}


def _relative_error(measured, expected):
    return abs(measured - expected) / abs(expected) if expected else abs(measured - expected)


def run(output, wp1_report_path=DEFAULT_WP1_REPORT, wp2_report_path=DEFAULT_WP2_REPORT,
        candidates=None, perturbations=None, ccx=None, timeout=300):
    output = Path(output)
    output.mkdir(parents=True)
    config = load_config()
    perturbations = default_perturbations(config) if perturbations is None else list(perturbations)
    require(any(item.name == "nominal" for item in perturbations),
            "WP3 pilot requires a nominal perturbation")
    if candidates is None:
        wp1_report = json.loads(Path(wp1_report_path).read_text(encoding="utf-8"))
        wp2_report = json.loads(Path(wp2_report_path).read_text(encoding="utf-8"))
        candidates = build_candidates(wp1_report, wp2_report, wp2_report_path)
    require(candidates, "Phase 13 WP3 pilot requires at least one candidate")
    nominal_e = design_module.E
    nominal_traction = design_module.TRACTION
    tolerance = float(config["scaling_model"]["relative_tolerance"])
    report = {
        "status": "failed",
        "phase": 13,
        "work_package": "WP3-pilot",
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
        "nominal_material": {"youngs_modulus_mpa": nominal_e, "traction_mpa": nominal_traction},
        "perturbations": [item.to_dict() for item in perturbations],
        "candidates": [],
    }
    failures = []
    max_scaling_error = 0.0
    started = time.perf_counter()
    try:
        for candidate in candidates:
            candidate_record = {
                "label": candidate.label,
                "design": candidate.design.to_dict(),
                "nominal_constraints": candidate.nominal_constraints,
                "robustness": robust_evaluation(candidate.nominal_constraints, config),
                "cases": {},
            }
            nominal_targets = None
            nominal_mesh_sha = None
            for perturbation in perturbations:
                case_dir = output / candidate.label / perturbation.name
                case_record = {"perturbation": perturbation.to_dict(), "status": "failed"}
                try:
                    with patched_material_load(perturbation):
                        screening = screen_candidate(candidate.design, case_dir, ccx, timeout)
                    require(design_module.E == nominal_e and design_module.TRACTION == nominal_traction,
                            "Phase 13 material/load constants were not restored")
                    targets = screening["level"]["targets"]
                    case_record.update({
                        "status": "passed",
                        "targets": targets,
                        "mesh_sha256": screening["level"]["mesh_sha256"],
                        "tetrahedra": screening["level"]["tetrahedra"],
                        "integration_gates_pass": screening["integration_gates_pass"],
                        "globals_restored": True,
                    })
                    if perturbation.name == "nominal":
                        nominal_targets = targets
                        nominal_mesh_sha = screening["level"]["mesh_sha256"]
                    else:
                        require(nominal_targets is not None, "Nominal WP3 case must run first")
                        measured = {
                            "end_mean_ux_mm": float(targets["end_mean_ux_mm"] / nominal_targets["end_mean_ux_mm"]),
                            "annulus_mean_sigma_xx_mpa": float(
                                targets["annulus_mean_sigma_xx_mpa"]
                                / nominal_targets["annulus_mean_sigma_xx_mpa"]),
                        }
                        expected = {
                            "end_mean_ux_mm": perturbation.displacement_factor,
                            "annulus_mean_sigma_xx_mpa": perturbation.stress_factor,
                        }
                        errors = {name: _relative_error(measured[name], expected[name])
                                  for name in expected}
                        max_scaling_error = max(max_scaling_error, *errors.values())
                        case_record["scaling"] = {
                            "measured_factors": measured,
                            "expected_factors": expected,
                            "relative_errors": errors,
                            "same_mesh_as_nominal": case_record["mesh_sha256"] == nominal_mesh_sha,
                            "passed": all(value <= tolerance for value in errors.values()),
                        }
                except Exception as error:
                    case_record["error"] = str(error)
                    failures.append(f"{candidate.label}/{perturbation.name}")
                    case_dir.mkdir(parents=True, exist_ok=True)
                    write_json(case_dir / "failure.json", case_record)
                    require(design_module.E == nominal_e and design_module.TRACTION == nominal_traction,
                            "Phase 13 material/load constants were not restored after failure")
                candidate_record["cases"][perturbation.name] = case_record
            report["candidates"].append(candidate_record)
        scaling_passed = max_scaling_error <= tolerance
        report["summary"] = {
            "candidates": len(candidates),
            "candidate_labels": [item.label for item in candidates],
            "planned_screening_cases": len(candidates) * len(perturbations),
            "passed_screening_cases": sum(
                case["status"] == "passed"
                for candidate in report["candidates"] for case in candidate["cases"].values()),
            "failures": failures,
            "max_scaling_relative_error": float(max_scaling_error),
            "scaling_tolerance": tolerance,
            "scaling_passed": scaling_passed,
            "robust_feasible_candidates": [
                candidate["label"] for candidate in report["candidates"]
                if candidate["robustness"]["feasible"]],
            "any_robust_feasible_candidate": any(
                candidate["robustness"]["feasible"] for candidate in report["candidates"]),
            "wall_time_s": float(time.perf_counter() - started),
        }
        require(not failures, f"Phase 13 WP3 screening failures: {failures}")
        require(scaling_passed,
                f"Phase 13 WP3 scaling gate failed: max relative error {max_scaling_error:.6g}")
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
        run(args.output, args.wp1_report, args.wp2_report, ccx=args.ccx, timeout=args.timeout)
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 13 WP3 sensitivity pilot passed: {args.output}")


if __name__ == "__main__":
    main()
