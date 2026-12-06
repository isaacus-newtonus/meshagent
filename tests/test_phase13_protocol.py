import json
import math
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "phase13_design_problem.json"
PROTOCOL = ROOT / "docs" / "PHASE13_PROTOCOL.md"


def load_problem():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def test_phase13_problem_is_frozen_and_not_run():
    problem = load_problem()
    assert problem["phase"] == 13
    assert problem["work_package"] == "WP1"
    assert problem["status"] == "protocol_frozen_not_run"
    assert PROTOCOL.is_file()


def test_design_variables_and_baseline_are_consistent():
    problem = load_problem()
    geometry = problem["geometry"]
    variables = geometry["variables"]
    assert variables["radius_mm"] == {"min": 3.0, "max": 6.0}
    assert variables["thickness_mm"] == {"min": 4.0, "max": 8.0}
    baseline = problem["objective"]["baseline"]
    volume = (geometry["length_mm"] * geometry["width_mm"]
              - math.pi * baseline["radius_mm"] ** 2) * baseline["thickness_mm"]
    mass = problem["material"]["density_tonne_per_mm3"] * volume * 1e6
    assert volume == pytest.approx(baseline["volume_mm3"], rel=1e-12)
    assert mass == pytest.approx(baseline["mass_g"], rel=1e-12)


def test_constraints_and_high_precision_gates_are_frozen():
    problem = load_problem()
    limits = {item["name"]: item["limit"] for item in problem["constraints"]}
    assert limits == {"end_mean_ux_mm": 0.0025, "annulus_mean_sigma_xx_mpa": 12.0}
    rerun = problem["high_precision_rerun"]
    assert rerun["mesh_sizes_mm"] == [1.25, 0.85, 0.75]
    assert rerun["mesh"]["max_tetrahedra_per_level"] == 120_000
    assert rerun["targets"]["end_mean_ux_mm"]["tolerance"] == 0.01
    assert rerun["targets"]["annulus_mean_sigma_xx_mpa"]["tolerance"] == 0.02
    assert rerun["targets"]["annulus_mean_sigma_xx_mpa"]["formal_order"] == 12
    assert rerun["cross_solver_relative_tolerance"] == 1e-6
    assert rerun["force_balance_relative_tolerance"] == 1e-3


def test_phase13_negative_domains_are_excluded():
    problem = load_problem()
    exclusions = set(problem["exclusions"])
    assert {"nonuniform_material", "thermal_coupling", "contact", "buckling"} <= exclusions
    assert problem["pilot_budget"]["max_screening_evaluations"] == 24
    assert problem["pilot_budget"]["max_high_precision_candidates_per_pilot"] == 3
