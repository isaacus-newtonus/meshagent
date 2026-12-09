import hashlib
import json

import pytest

from mesh_agent.physics import phase13_design as design_module
from mesh_agent.physics.phase13_design import Design
from mesh_agent.physics.phase13_sensitivity import (
    CONFIG_PATH,
    Candidate,
    Perturbation,
    build_candidates,
    default_perturbations,
    lightest_finalists,
    load_config,
    patched_material_load,
    robust_evaluation,
    run,
)


def _constraints(displacement_upper=0.0024, stress_upper=11.5):
    return {
        "end_mean_ux_mm": {
            "limit": 0.0025,
            "conservative_upper_bound": displacement_upper,
            "feasible": displacement_upper <= 0.0025,
        },
        "annulus_mean_sigma_xx_mpa": {
            "limit": 12.0,
            "conservative_upper_bound": stress_upper,
            "feasible": stress_upper <= 12.0,
        },
    }


def test_wp3_config_freezes_expected_perturbations():
    config = load_config()
    perturbations = default_perturbations(config)
    assert [item.name for item in perturbations] == [
        "nominal", "low_modulus", "high_modulus",
        "low_traction", "high_traction", "worst_displacement",
    ]
    worst = perturbations[-1]
    assert worst.displacement_factor == pytest.approx(1.1 / 0.9)
    assert worst.stress_factor == pytest.approx(1.1)
    assert CONFIG_PATH.is_file()


@pytest.mark.parametrize("factor", [0.0, -1.0, float("nan"), float("inf")])
def test_invalid_perturbation_factor_is_rejected(factor):
    with pytest.raises(ValueError):
        Perturbation("invalid", factor, 1.0)


def test_lightest_feasible_finalist_per_strategy():
    def repeat(repeat_id, design, feasible=True):
        return {"repeat": repeat_id, "metrics": {
            "finalist_design": design,
            "finalist_high_precision_status": "passed",
            "finalist_feasible": feasible,
            "finalist_minimum_normalized_margin": 0.05,
        }}

    wp2 = {"strategies": {
        "bayesian": {"repeats": [
            repeat(1, {"radius_mm": 4.5, "thickness_mm": 4.0, "mass_g": 28.2}),
            repeat(2, {"radius_mm": 4.8, "thickness_mm": 4.0, "mass_g": 27.9}),
            repeat(3, {"radius_mm": 3.0, "thickness_mm": 4.0, "mass_g": 20.0},
                   feasible=False),
        ]},
    }}
    assert lightest_finalists(wp2)["bayesian"] == Design(4.8, 4.0)


def test_build_candidates_deduplicates_wp1_recommendation(tmp_path):
    design = Design(4.5, 4.0)
    candidate_dir = tmp_path / "high_precision" / design.name
    candidate_dir.mkdir(parents=True)
    (candidate_dir / "report.json").write_text(json.dumps({
        "status": "passed", "feasible": True,
        "constraints": _constraints(),
    }), encoding="utf-8")
    wp2 = {"strategies": {"bayesian": {"repeats": [{
        "repeat": 1,
        "metrics": {
            "finalist_design": design.to_dict(),
            "finalist_high_precision_status": "passed",
            "finalist_feasible": True,
            "finalist_minimum_normalized_margin": 0.03,
        },
    }]}}}
    wp1 = {"recommendation": {
        "status": "passed", "recommendable": True,
        "design": design.to_dict(), "constraints": _constraints(),
    }}
    candidates = build_candidates(wp1, wp2, tmp_path / "report.json")
    assert [candidate.label for candidate in candidates] == ["bayesian"]


def test_robust_evaluation_uses_worst_case_multipliers():
    config = load_config()
    robust = robust_evaluation(_constraints(0.0020, 10.0), config)
    assert robust["targets"]["end_mean_ux_mm"]["robust_upper_bound"] == pytest.approx(
        0.0020 * 1.1 / 0.9)
    assert robust["targets"]["annulus_mean_sigma_xx_mpa"]["robust_upper_bound"] == pytest.approx(11.0)
    assert robust["feasible"] is True

    fragile = robust_evaluation(_constraints(0.0024, 11.5), config)
    assert fragile["feasible"] is False


def test_patched_material_load_restores_globals_after_error():
    original_e = design_module.E
    original_traction = design_module.TRACTION
    perturbation = Perturbation("worst_displacement", 0.9, 1.1)
    with pytest.raises(RuntimeError, match="simulated"):
        with patched_material_load(perturbation):
            assert design_module.E == pytest.approx(original_e * 0.9)
            assert design_module.TRACTION == pytest.approx(original_traction * 1.1)
            raise RuntimeError("simulated failure")
    assert design_module.E == original_e
    assert design_module.TRACTION == original_traction


def _verify_sha256sums(output):
    for line in (output / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, relative = line.split("  ", 1)
        assert hashlib.sha256((output / relative).read_bytes()).hexdigest() == expected


def test_phase13_wp3_pilot_end_to_end(tmp_path):
    original_e = design_module.E
    original_traction = design_module.TRACTION
    candidate = Candidate("synthetic", Design(4.5, 4.5), _constraints())
    perturbations = [
        Perturbation("nominal", 1.0, 1.0),
        Perturbation("high_traction", 1.0, 1.1),
        Perturbation("low_modulus", 0.9, 1.0),
    ]
    report = run(tmp_path / "pilot", candidates=[candidate], perturbations=perturbations)
    assert report["status"] == "passed"
    assert report["summary"]["planned_screening_cases"] == 3
    assert report["summary"]["scaling_passed"] is True
    cases = report["candidates"][0]["cases"]
    assert cases["high_traction"]["scaling"]["measured_factors"][
        "annulus_mean_sigma_xx_mpa"] == pytest.approx(1.1, rel=0.01)
    assert cases["low_modulus"]["scaling"]["measured_factors"][
        "end_mean_ux_mm"] == pytest.approx(1.0 / 0.9, rel=0.01)
    assert design_module.E == original_e
    assert design_module.TRACTION == original_traction
    assert json.loads((tmp_path / "pilot" / "report.json").read_text())["status"] == "passed"
    _verify_sha256sums(tmp_path / "pilot")
