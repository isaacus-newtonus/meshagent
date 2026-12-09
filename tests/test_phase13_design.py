import hashlib
import json
import math
from pathlib import Path

import meshio
import pytest

from mesh_agent.physics.phase13_design import (
    CONFIG_PATH,
    Design,
    LENGTH,
    PROTOCOL_PATH,
    WIDTH,
    _constraint_evaluation,
    _select_candidates,
    analyze_step,
    bind_design,
    digest,
    expected_areas,
    export_step,
    generate_mesh,
    run,
    validate_calculix_input,
    validate_mesh_sizes,
    verify_mesh,
    write_calculix_input,
)


def test_design_domain_and_mass_formula():
    design = Design(3.0, 5.5)
    volume = (LENGTH * WIDTH - math.pi * 3.0**2) * 5.5
    assert design.volume_mm3 == pytest.approx(volume, rel=1e-12)
    assert design.mass_g == pytest.approx(volume * 7.85e-9 * 1e6, rel=1e-12)
    assert Design(4.0, 6.0).mass_g == pytest.approx(42.84849577625473, rel=1e-12)


@pytest.mark.parametrize("radius,thickness", [
    (2.9, 6.0), (6.1, 6.0), (4.0, 3.9), (4.0, 8.1),
    (float("nan"), 6.0), (4.0, float("inf")),
])
def test_invalid_design_parameters_are_rejected(radius, thickness):
    with pytest.raises(ValueError):
        Design(radius, thickness)


def test_expected_areas_use_variable_thickness():
    design = Design(3.0, 5.5)
    areas = expected_areas(design)
    assert areas["fixed_end"] == pytest.approx(WIDTH * 5.5)
    assert areas["y_min"] == pytest.approx(LENGTH * 5.5)
    assert areas["z_min"] == pytest.approx(LENGTH * WIDTH - math.pi * 3.0**2)
    assert areas["bore"] == pytest.approx(2 * math.pi * 3.0 * 5.5)


def test_variable_thickness_step_binding(tmp_path):
    design = Design(3.0, 5.5)
    step = export_step(tmp_path / "geometry.step", design)
    analysis = analyze_step(step)
    binding = bind_design(analysis, design)
    assert binding["coverage"] == {"surface_count": 7, "bound_count": 7, "complete": True}
    assert binding["cad_volume_mm3"] == pytest.approx(design.volume_mm3, rel=1e-12)
    assert set(binding["regions"]) == {
        "fixed_end", "load_end", "y_min", "y_max", "z_min", "z_max", "bore",
    }


def test_mesh_generation_verification_and_input_validation(tmp_path):
    design = Design(3.0, 5.5)
    step = export_step(tmp_path / "geometry.step", design)
    analysis = analyze_step(step)
    binding = bind_design(analysis, design)
    mesh_path = tmp_path / "mesh.msh"
    generation = generate_mesh(step, mesh_path, design, binding, 1.8)
    mesh, mesh_binding, audit, metrics = verify_mesh(mesh_path, design, binding)
    assert audit["status"] == "passed"
    assert generation["tetrahedra"] > 0
    assert metrics["volume_relative_error"] <= 0.01
    assert set(mesh_binding) == set(expected_areas(design))
    data = meshio.gmsh.read(mesh_path)
    input_path = tmp_path / "job.inp"
    metadata = write_calculix_input(data, design, input_path)
    validate_calculix_input(input_path, metadata["applied_force_n"])
    input_path.write_text(
        input_path.read_text(encoding="utf-8").replace("FIXED_END, 1, 3", ""),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        validate_calculix_input(input_path, metadata["applied_force_n"])


def test_constraint_evaluation_converts_relative_uncertainty():
    summary = {
        "end_mean_ux_mm": {"reference_value": 2.0, "reference_uncertainty": 0.01},
        "annulus_mean_sigma_xx_mpa": {"reference_value": 10.0, "reference_uncertainty": 0.02},
    }
    records = [{"integration": {"stress_refinement_delta": 0.001}}]
    evaluation = _constraint_evaluation(summary, records)
    assert evaluation["end_mean_ux_mm"]["conservative_upper_bound"] == pytest.approx(2.02)
    assert evaluation["annulus_mean_sigma_xx_mpa"]["conservative_upper_bound"] == pytest.approx(10.21)


def test_candidate_selection_prefers_coarse_feasible_lighter_design():
    baseline = Design(4.0, 6.0)
    screening = [
        {"status": "passed", "design": baseline.to_dict(), "raw_constraints_met": True,
         "mass_reduction_fraction": 0.0, "integration_gates_pass": False},
        {"status": "passed", "design": Design(3.0, 5.5).to_dict(), "raw_constraints_met": True,
         "mass_reduction_fraction": 0.06, "integration_gates_pass": False},
        {"status": "passed", "design": Design(3.0, 5.0).to_dict(), "raw_constraints_met": False,
         "mass_reduction_fraction": 0.14, "integration_gates_pass": True},
    ]
    selected = _select_candidates(screening, baseline, 1)
    assert selected == [Design(3.0, 5.5)]


@pytest.mark.parametrize("sizes", [(1.0, 1.0), (0.0, 0.5), (1.0, -0.5)])
def test_invalid_mesh_sizes_are_rejected(sizes):
    with pytest.raises(ValueError):
        validate_mesh_sizes(*sizes)


def _verify_sha256sums(output):
    for line in (output / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, relative = line.split("  ", 1)
        assert hashlib.sha256((output / relative).read_bytes()).hexdigest() == expected


def test_phase13_wp1_end_to_end_pilot(tmp_path):
    output = tmp_path / "evidence"
    report = run(
        output,
        screening_designs=[Design(4.0, 6.0), Design(3.0, 5.5)],
        max_high_precision_candidates=1,
    )
    assert report["status"] == "passed"
    assert report["protocol_sha256"] == digest(PROTOCOL_PATH)
    assert report["config_sha256"] == digest(CONFIG_PATH)
    assert report["summary"]["screening_evaluations"] == 2
    assert report["summary"]["high_precision_candidates"] == 2
    assert report["summary"]["recommendation_found"] is True
    assert report["recommendation"]["design"]["radius_mm"] == 3.0
    assert report["recommendation"]["design"]["thickness_mm"] == 5.5
    assert report["recommendation"]["mass_reduction_fraction"] >= 0.02
    for candidate in report["high_precision"].values():
        assert candidate["status"] == "passed"
        assert candidate["crosscheck"]["status"] == "passed"
        assert all(level["integration"]["gates"].values() for level in candidate["levels"])
    assert json.loads((output / "report.json").read_text())["status"] == "passed"
    _verify_sha256sums(output)
