"""Phase 13 WP2 same-budget search strategy comparison."""

import argparse
import json
import math
from pathlib import Path
import platform
import time

import gmsh
import meshio
import numpy as np
import skfem
from scipy.stats import qmc, t as student_t

from ..benchmarks.bayesian import expected_improvement
from .calculix import find_ccx
from .phase13_design import (
    CONFIG_PATH as WP1_CONFIG_PATH,
    PROTOCOL_PATH as WP1_PROTOCOL_PATH,
    Design,
    PROBLEM,
    digest,
    evaluate_candidate,
    require,
    screen_candidate,
    write_json,
    write_sha256sums,
)

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase13_wp2_search.json"
PROTOCOL_PATH = ROOT / "docs" / "PHASE13_WP2_PROTOCOL.md"
RADIUS_DOMAIN = PROBLEM["geometry"]["variables"]["radius_mm"]
THICKNESS_DOMAIN = PROBLEM["geometry"]["variables"]["thickness_mm"]
LOWER = np.array([RADIUS_DOMAIN["min"], THICKNESS_DOMAIN["min"]], dtype=float)
UPPER = np.array([RADIUS_DOMAIN["max"], THICKNESS_DOMAIN["max"]], dtype=float)
BASELINE = Design(PROBLEM["objective"]["baseline"]["radius_mm"],
                  PROBLEM["objective"]["baseline"]["thickness_mm"])
CONSTRAINT_LIMITS = {item["name"]: float(item["limit"]) for item in PROBLEM["constraints"]}
MINIMUM_REDUCTION = float(PROBLEM["recommendation"]["minimum_mass_reduction_fraction"])


def load_config(path=CONFIG_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _round_design(radius, thickness):
    return Design(round(float(radius), 3), round(float(thickness), 3))


def _to_unit(design):
    return (np.array([design.radius_mm, design.thickness_mm], dtype=float) - LOWER) / (UPPER - LOWER)


def _from_unit(point):
    values = LOWER + np.asarray(point, dtype=float) * (UPPER - LOWER)
    return _round_design(values[0], values[1])


def _key(design):
    return (round(design.radius_mm, 6), round(design.thickness_mm, 6))


def _successful(history):
    return [record for record in history if record["status"] == "passed"]


def _objective(record):
    mass = float(record["design"]["mass_g"]) / BASELINE.mass_g
    targets = record["level"]["targets"]
    violation = max(
        0.0,
        targets["end_mean_ux_mm"] / CONSTRAINT_LIMITS["end_mean_ux_mm"] - 1.0,
        targets["annulus_mean_sigma_xx_mpa"] / CONSTRAINT_LIMITS["annulus_mean_sigma_xx_mpa"] - 1.0,
    )
    return mass + 10.0 * violation


def _untried_grid(history):
    tried = {_key(Design(record["design"]["radius_mm"], record["design"]["thickness_mm"]))
             for record in history if record.get("design") is not None}
    axes = [np.linspace(LOWER[index], UPPER[index], 13) for index in range(2)]
    candidates = [_round_design(radius, thickness) for radius in axes[0] for thickness in axes[1]]
    candidates = [design for design in candidates if _key(design) not in tried]
    return sorted(candidates, key=lambda design: design.mass_g)


def grid_lhs_designs(seed, budget):
    require(type(budget) is int and budget > 0, "Search budget must be a positive integer")
    designs = [BASELINE]
    if budget > 1:
        sampler = qmc.LatinHypercube(d=2, seed=seed)
        points = sampler.random(budget - 1)
        designs.extend(_from_unit(point) for point in points)
    return designs[:budget]


class BayesianStrategy:
    def __init__(self, seed, budget):
        require(type(budget) is int and budget > 0, "Search budget must be a positive integer")
        self.budget = budget
        self.initial = grid_lhs_designs(seed, min(4, budget))
        self.index = 0

    def propose(self, history):
        if self.index < len(self.initial):
            design = self.initial[self.index]
            self.index += 1
            return design
        successful = _successful(history)
        if not successful:
            candidates = _untried_grid(history)
            require(candidates, "Bayesian strategy exhausted the candidate grid")
            return candidates[0]
        observed_x = np.array([_to_unit(Design(record["design"]["radius_mm"],
                                               record["design"]["thickness_mm"]))
                               for record in successful])
        observed_y = -np.array([_objective(record) for record in successful])
        axes = [np.linspace(0.0, 1.0, 31), np.linspace(0.0, 1.0, 31)]
        mesh = np.meshgrid(*axes, indexing="ij")
        candidates_unit = np.stack([axis.ravel() for axis in mesh], axis=1)
        tried = {_key(Design(record["design"]["radius_mm"], record["design"]["thickness_mm"]))
                 for record in history if record.get("design") is not None}
        candidates = []
        for point in candidates_unit:
            design = _from_unit(point)
            if _key(design) not in tried:
                candidates.append(design)
        require(candidates, "Bayesian strategy exhausted the candidate grid")
        candidate_unit = np.array([_to_unit(design) for design in candidates])
        acquisition = expected_improvement(observed_x, observed_y, candidate_unit)
        return candidates[int(np.argmax(acquisition))]


class ScriptedConstrainedAgent:
    def __init__(self, seed, budget):
        require(type(budget) is int and budget > 0, "Search budget must be a positive integer")
        self.budget = budget
        self.initial = [
            BASELINE,
            _round_design(RADIUS_DOMAIN["min"], THICKNESS_DOMAIN["min"]),
            _round_design(RADIUS_DOMAIN["max"], THICKNESS_DOMAIN["min"]),
            _round_design((RADIUS_DOMAIN["min"] + RADIUS_DOMAIN["max"]) / 2,
                          THICKNESS_DOMAIN["min"]),
        ][:budget]
        self.index = 0

    def propose(self, history):
        if self.index < len(self.initial):
            design = self.initial[self.index]
            self.index += 1
            return design
        successful = _successful(history)
        if not successful:
            candidates = _untried_grid(history)
            require(candidates, "Scripted agent exhausted the candidate grid")
            return candidates[0]
        feasible = [record for record in successful if record["raw_constraints_met"]]
        best = min(feasible or successful, key=lambda record: (
            0 if record["raw_constraints_met"] else 1,
            record["design"]["mass_g"] if record["raw_constraints_met"] else _objective(record),
        ))
        center = Design(best["design"]["radius_mm"], best["design"]["thickness_mm"])
        tried = {_key(Design(record["design"]["radius_mm"], record["design"]["thickness_mm"]))
                 for record in history if record.get("design") is not None}
        neighbors = []
        for radius_step in (-0.5, 0.0, 0.5):
            for thickness_step in (-0.5, 0.0, 0.5):
                if radius_step == 0 and thickness_step == 0:
                    continue
                radius = center.radius_mm + radius_step
                thickness = center.thickness_mm + thickness_step
                if not (RADIUS_DOMAIN["min"] <= radius <= RADIUS_DOMAIN["max"]
                        and THICKNESS_DOMAIN["min"] <= thickness <= THICKNESS_DOMAIN["max"]):
                    continue
                candidate = _round_design(radius, thickness)
                if _key(candidate) not in tried:
                    neighbors.append(candidate)
        if neighbors:
            return sorted(neighbors, key=lambda design: design.mass_g)[0]
        if not best["raw_constraints_met"] and center.thickness_mm < THICKNESS_DOMAIN["max"]:
            return _round_design(center.radius_mm, center.thickness_mm + 0.5)
        candidates = _untried_grid(history)
        require(candidates, "Scripted agent exhausted the candidate grid")
        return candidates[0]


def make_strategy(name, seed, budget):
    if name == "grid_lhs":
        return ListGridStrategy(grid_lhs_designs(seed, budget))
    if name == "bayesian":
        return BayesianStrategy(seed, budget)
    if name == "scripted_constrained_agent":
        return ScriptedConstrainedAgent(seed, budget)
    raise ValueError(f"Unknown Phase 13 search strategy: {name}")


class ListGridStrategy:
    def __init__(self, designs):
        self.designs = list(designs)
        self.index = 0

    def propose(self, history):
        if self.index >= len(self.designs):
            candidates = _untried_grid(history)
            require(candidates, "Grid strategy exhausted the candidate grid")
            return candidates[0]
        design = self.designs[self.index]
        self.index += 1
        return design


def _select_finalist(history):
    successful = _successful(history)
    if not successful:
        return None
    preferred = [record for record in successful
                 if record["raw_constraints_met"]
                 and record["mass_reduction_fraction"] >= MINIMUM_REDUCTION]
    pool = preferred or successful
    best = min(pool, key=lambda record: record["design"]["mass_g"])
    return Design(best["design"]["radius_mm"], best["design"]["thickness_mm"])


def _history_summary(record):
    summary = {"status": record["status"], "design": record.get("design"),
               "evaluated": bool(record.get("evaluated", False))}
    if record["status"] == "passed":
        summary.update({
            "targets": record["level"]["targets"],
            "raw_constraints_met": record["raw_constraints_met"],
            "mass_reduction_fraction": record["mass_reduction_fraction"],
            "integration_gates_pass": record["integration_gates_pass"],
            "screening_wall_time_s": record["level"]["cost"]["total_wall_time_s"],
        })
    elif "error" in record:
        summary["error"] = record["error"]
    return summary


def _repeat_metrics(history, screening_wall_time, finalist, finalist_hp):
    successful = _successful(history)
    best_mass = min((record["design"]["mass_g"] for record in successful), default=None)
    metrics = {
        "nominal_screening_evaluations": len(history),
        "actual_screening_solves": sum(record.get("evaluated", False) for record in history),
        "duplicate_evaluations": sum(record["status"] == "duplicate" for record in history),
        "screening_failures": sum(record["status"] == "failed" for record in history),
        "raw_feasible_count": sum(record["raw_constraints_met"] for record in successful),
        "best_screening_mass_g": best_mass,
        "screening_wall_time_s": float(screening_wall_time),
        "finalist_design": None if finalist is None else finalist.to_dict(),
        "finalist_high_precision_status": None,
        "finalist_feasible": None,
        "finalist_mass_reduction_fraction": None,
        "finalist_minimum_normalized_margin": None,
    }
    if finalist_hp is not None:
        metrics["finalist_high_precision_status"] = finalist_hp["status"]
        if finalist_hp["status"] == "passed":
            metrics["finalist_feasible"] = bool(finalist_hp["feasible"])
            metrics["finalist_mass_reduction_fraction"] = float(finalist_hp["mass_reduction_fraction"])
            metrics["finalist_minimum_normalized_margin"] = float(min(
                item["normalized_margin"] for item in finalist_hp["constraints"].values()
            ))
    return metrics


def _aggregate(repeats):
    numeric = (
        "actual_screening_solves", "duplicate_evaluations", "screening_failures",
        "raw_feasible_count", "best_screening_mass_g", "screening_wall_time_s",
        "finalist_mass_reduction_fraction", "finalist_minimum_normalized_margin",
    )
    aggregate = {}
    for name in numeric:
        values = [repeat["metrics"][name] for repeat in repeats
                  if repeat["metrics"][name] is not None]
        if not values:
            aggregate[name] = {"count": 0, "mean": None, "std": None, "min": None, "max": None}
            continue
        array = np.asarray(values, dtype=float)
        aggregate[name] = {
            "count": int(len(values)), "mean": float(array.mean()),
            "std": float(array.std(ddof=1)) if len(values) > 1 else 0.0,
            "min": float(array.min()), "max": float(array.max()),
        }
    aggregate["finalist_high_precision_passed"] = sum(
        repeat["metrics"]["finalist_high_precision_status"] == "passed" for repeat in repeats
    )
    aggregate["finalist_feasible"] = sum(
        repeat["metrics"]["finalist_feasible"] is True for repeat in repeats
    )
    return aggregate


def _paired_statistics(strategy_repeats, reference_repeats, metric):
    differences = []
    for strategy, reference in zip(strategy_repeats, reference_repeats):
        first = strategy["metrics"][metric]
        second = reference["metrics"][metric]
        if first is not None and second is not None:
            differences.append(float(first - second))
    if not differences:
        return {"count": 0, "mean": None, "std": None, "ci95": None}
    array = np.asarray(differences, dtype=float)
    mean = float(array.mean())
    std = float(array.std(ddof=1)) if len(array) > 1 else 0.0
    ci95 = None
    if len(array) > 1:
        half = float(student_t.ppf(0.975, len(array) - 1) * std / math.sqrt(len(array)))
        ci95 = [mean - half, mean + half]
    return {"count": int(len(array)), "mean": mean, "std": std, "ci95": ci95}


def _high_precision_summary(report):
    return {
        "status": report["status"],
        "design": report.get("design"),
        "feasible": report.get("feasible"),
        "recommendable": report.get("recommendable"),
        "mass_reduction_fraction": report.get("mass_reduction_fraction"),
        "constraints": report.get("constraints"),
        "crosscheck": report.get("crosscheck"),
    }


def run(output, ccx=None, timeout=300, config_path=CONFIG_PATH):
    config_path = Path(config_path)
    config = load_config(config_path)
    require(config["phase"] == 13 and config["work_package"] == "WP2",
            "Expected a Phase 13 WP2 search configuration")
    require(len(config["seeds"]) == config["repeats"],
            "WP2 seed count must match repeat count")
    require(config["screening_evaluations_per_repeat"] > 0,
            "WP2 screening budget must be positive")
    output = Path(output)
    output.mkdir(parents=True)
    report = {
        "status": "failed", "phase": 13, "work_package": "WP2",
        "protocol_sha256": digest(PROTOCOL_PATH),
        "config_sha256": digest(config_path),
        "wp1_protocol_sha256": digest(WP1_PROTOCOL_PATH),
        "wp1_config_sha256": digest(WP1_CONFIG_PATH),
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "gmsh": gmsh.__version__, "scikit_fem": skfem.__version__,
            "meshio": meshio.__version__, "numpy": np.__version__, "ccx": find_ccx(ccx),
        },
        "spec": config,
        "baseline_high_precision": None,
        "strategies": {}, "paired_vs_grid_lhs": {},
    }
    high_precision_cache = {}
    try:
        baseline_dir = output / "high_precision" / BASELINE.name
        baseline_hp = evaluate_candidate(BASELINE, baseline_dir, ccx, timeout)
        require(baseline_hp["status"] == "passed", "WP2 shared baseline high-precision rerun failed")
        high_precision_cache[BASELINE.name] = (baseline_dir, baseline_hp)
        report["baseline_high_precision"] = {
            "path": str(baseline_dir.relative_to(output)),
            **_high_precision_summary(baseline_hp),
        }
        for strategy_name in config["strategies"]:
            strategy_report = {"repeats": []}
            report["strategies"][strategy_name] = strategy_report
            for repeat_index, seed in enumerate(config["seeds"], start=1):
                budget = int(config["screening_evaluations_per_repeat"])
                strategy = make_strategy(strategy_name, seed, budget)
                repeat_dir = output / strategy_name / f"repeat-{repeat_index}"
                repeat_dir.mkdir(parents=True)
                history = []
                seen = set()
                wall_started = time.perf_counter()
                for evaluation_index in range(budget):
                    evaluation_dir = repeat_dir / f"evaluation-{evaluation_index + 1}"
                    try:
                        design = strategy.propose(history)
                        key = _key(design)
                        if key in seen:
                            record = {"status": "duplicate", "design": design.to_dict(),
                                      "evaluated": False}
                        else:
                            seen.add(key)
                            try:
                                record = screen_candidate(design, evaluation_dir, ccx, timeout)
                                record["evaluated"] = True
                            except Exception as error:
                                record = {"status": "failed", "design": design.to_dict(),
                                          "error": str(error), "evaluated": True}
                                evaluation_dir.mkdir(parents=True, exist_ok=True)
                                write_json(evaluation_dir / "failure.json", record)
                    except Exception as error:
                        record = {"status": "failed", "design": None, "error": str(error),
                                  "evaluated": False}
                        evaluation_dir.mkdir(parents=True, exist_ok=True)
                        write_json(evaluation_dir / "failure.json", record)
                    history.append(record)
                    write_json(repeat_dir / f"evaluation-{evaluation_index + 1}.json",
                               _history_summary(record))
                screening_wall = time.perf_counter() - wall_started
                finalist = _select_finalist(history)
                finalist_hp = None
                finalist_path = None
                if finalist is not None:
                    if finalist.name not in high_precision_cache:
                        candidate_dir = output / "high_precision" / finalist.name
                        try:
                            candidate_hp = evaluate_candidate(finalist, candidate_dir, ccx, timeout)
                        except Exception as error:
                            candidate_hp = {"status": "failed", "design": finalist.to_dict(),
                                            "error": str(error)}
                            candidate_dir.mkdir(parents=True, exist_ok=True)
                            write_json(candidate_dir / "failure.json", candidate_hp)
                        high_precision_cache[finalist.name] = (candidate_dir, candidate_hp)
                    finalist_path, finalist_hp = high_precision_cache[finalist.name]
                metrics = _repeat_metrics(history, screening_wall, finalist, finalist_hp)
                strategy_report["repeats"].append({
                    "repeat": repeat_index, "seed": int(seed), "path": str(repeat_dir.relative_to(output)),
                    "history": [_history_summary(record) for record in history],
                    "finalist_high_precision_path": (
                        None if finalist_path is None else str(finalist_path.relative_to(output))
                    ),
                    "metrics": metrics,
                })
            strategy_report["aggregate"] = _aggregate(strategy_report["repeats"])
        reference = report["strategies"].get("grid_lhs", {}).get("repeats", [])
        for strategy_name, strategy_report in report["strategies"].items():
            if strategy_name == "grid_lhs":
                continue
            report["paired_vs_grid_lhs"][strategy_name] = {
                metric: _paired_statistics(strategy_report["repeats"], reference, metric)
                for metric in (
                    "best_screening_mass_g", "screening_wall_time_s",
                    "finalist_mass_reduction_fraction", "finalist_minimum_normalized_margin",
                )
            }
        total_nominal = sum(
            len(strategy["repeats"]) * config["screening_evaluations_per_repeat"]
            for strategy in report["strategies"].values()
        )
        total_actual = sum(
            repeat["metrics"]["actual_screening_solves"]
            for strategy in report["strategies"].values() for repeat in strategy["repeats"]
        )
        report["summary"] = {
            "strategies": len(report["strategies"]),
            "repeats_per_strategy": int(config["repeats"]),
            "nominal_screening_evaluations": int(total_nominal),
            "actual_screening_solves": int(total_actual),
            "unique_high_precision_candidates": len(high_precision_cache),
            "baseline_high_precision_status": baseline_hp["status"],
        }
        for strategy_name, strategy_report in report["strategies"].items():
            require(len(strategy_report["repeats"]) == config["repeats"],
                    f"{strategy_name} did not complete all repeats")
            for repeat in strategy_report["repeats"]:
                require(repeat["metrics"]["nominal_screening_evaluations"]
                        == config["screening_evaluations_per_repeat"],
                        f"{strategy_name} exceeded or underused the screening budget")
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
    parser.add_argument("--ccx", help="CalculiX executable override")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    args = parser.parse_args()
    try:
        run(args.output, args.ccx, args.timeout, args.config)
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 13 WP2 search comparison passed: {args.output}")


if __name__ == "__main__":
    main()


