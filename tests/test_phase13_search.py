import hashlib
import json
from pathlib import Path

import pytest

from mesh_agent.physics.phase13_search import (
    BASELINE,
    CONFIG_PATH,
    PROTOCOL_PATH,
    BayesianStrategy,
    ScriptedConstrainedAgent,
    _paired_statistics,
    _repeat_metrics,
    _select_finalist,
    grid_lhs_designs,
    make_strategy,
    run,
)


def _record(design, feasible=True, mass_reduction=0.1, status="passed", evaluated=True):
    return {
        "status": status,
        "design": design.to_dict(),
        "evaluated": evaluated,
        "level": {"targets": {"end_mean_ux_mm": 0.002, "annulus_mean_sigma_xx_mpa": 11.0}},
        "raw_constraints_met": feasible,
        "mass_reduction_fraction": mass_reduction,
        "integration_gates_pass": True,
    }


def test_grid_lhs_is_deterministic_unique_and_budgeted():
    first = grid_lhs_designs(7, 12)
    second = grid_lhs_designs(7, 12)
    assert first == second
    assert len(first) == 12
    assert first[0] == BASELINE
    assert len({(design.radius_mm, design.thickness_mm) for design in first}) == 12


def test_bayesian_strategy_adapts_after_initial_designs():
    strategy = BayesianStrategy(1, 6)
    initial = [strategy.propose([]) for _ in range(4)]
    history = [_record(design, feasible=index != 2, mass_reduction=0.05 + index * 0.01)
               for index, design in enumerate(initial)]
    proposed = strategy.propose(history)
    assert proposed not in initial
    assert 3.0 <= proposed.radius_mm <= 6.0
    assert 4.0 <= proposed.thickness_mm <= 8.0


def test_scripted_agent_initial_exploration_is_deterministic():
    first = ScriptedConstrainedAgent(42, 12)
    second = ScriptedConstrainedAgent(42, 12)
    assert [first.propose([]) for _ in range(4)] == [second.propose([]) for _ in range(4)]


def test_scripted_agent_stays_in_domain_after_initial_exploration():
    from mesh_agent.physics.phase13_design import Design

    agent = ScriptedConstrainedAgent(1, 12)
    initial = [agent.propose([]) for _ in range(4)]
    history = [_record(design, feasible=design.thickness_mm > 4.0,
                       mass_reduction=0.05 + index * 0.01)
               for index, design in enumerate(initial)]
    history.append({"status": "failed", "design": None, "error": "boom", "evaluated": False})
    for _ in range(8):
        proposed = agent.propose(history)
        assert 3.0 <= proposed.radius_mm <= 6.0
        assert 4.0 <= proposed.thickness_mm <= 8.0
        history.append(_record(proposed, feasible=True, mass_reduction=0.1))


def test_unknown_strategy_is_rejected():
    with pytest.raises(ValueError):
        make_strategy("unknown", 1, 12)


def test_finalist_selection_prefers_feasible_lighter_design():
    from mesh_agent.physics.phase13_design import Design

    heavy_feasible = _record(Design(4.0, 5.0), feasible=True, mass_reduction=0.10)
    light_infeasible = _record(Design(5.0, 4.0), feasible=False, mass_reduction=0.20)
    light_feasible = _record(Design(4.5, 4.5), feasible=True, mass_reduction=0.15)
    selected = _select_finalist([heavy_feasible, light_infeasible, light_feasible])
    assert selected == Design(4.5, 4.5)


def test_repeat_metrics_count_duplicates_and_failures():
    from mesh_agent.physics.phase13_design import Design

    history = [
        _record(BASELINE),
        _record(Design(4.5, 4.5)),
        {"status": "duplicate", "design": BASELINE.to_dict(), "evaluated": False},
        {"status": "failed", "design": Design(5.0, 5.0).to_dict(),
         "error": "boom", "evaluated": True},
    ]
    metrics = _repeat_metrics(history, 1.25, None, None)
    assert metrics["nominal_screening_evaluations"] == 4
    assert metrics["actual_screening_solves"] == 3
    assert metrics["duplicate_evaluations"] == 1
    assert metrics["screening_failures"] == 1
    assert metrics["raw_feasible_count"] == 2


def test_paired_statistics_use_student_t_interval():
    strategy = [{"metrics": {"value": 2.0}}, {"metrics": {"value": 2.2}}, {"metrics": {"value": 1.9}}]
    reference = [{"metrics": {"value": 1.0}}, {"metrics": {"value": 1.1}}, {"metrics": {"value": 1.0}}]
    statistics = _paired_statistics(strategy, reference, "value")
    assert statistics["count"] == 3
    assert statistics["mean"] == pytest.approx(1.0)
    assert statistics["ci95"] is not None


def _verify_sha256sums(output):
    for line in (output / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, relative = line.split("  ", 1)
        assert hashlib.sha256((output / relative).read_bytes()).hexdigest() == expected


def test_wp2_small_budget_end_to_end(tmp_path):
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    config["repeats"] = 1
    config["seeds"] = [1]
    config["screening_evaluations_per_repeat"] = 4
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    output = tmp_path / "evidence"
    report = run(output, config_path=config_path)
    assert report["status"] == "passed"
    assert report["protocol_sha256"] == hashlib.sha256(PROTOCOL_PATH.read_bytes()).hexdigest()
    assert report["summary"]["strategies"] == 3
    assert report["summary"]["nominal_screening_evaluations"] == 12
    assert report["summary"]["actual_screening_solves"] == 12
    assert report["summary"]["baseline_high_precision_status"] == "passed"
    for strategy in report["strategies"].values():
        assert len(strategy["repeats"]) == 1
        assert strategy["repeats"][0]["metrics"]["nominal_screening_evaluations"] == 4
    assert json.loads((output / "report.json").read_text())["status"] == "passed"
    _verify_sha256sums(output)
