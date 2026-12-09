import copy
import hashlib
import json
from pathlib import Path

import pytest

from mesh_agent.physics.phase12_external import (
    DEFAULT_STEP,
    EXPECTED_SHA256,
    PROTOCOL,
    REGIONS,
    analyze_step,
    bind_external_case,
    binding_negative_cases,
    digest,
    run,
    validate_mesh_sizes,
    validate_pressure,
)


def test_ftc11_frozen_geometry_and_semantic_binding():
    analysis = analyze_step(DEFAULT_STEP)
    binding = bind_external_case(analysis)
    assert analysis["sha256"] == EXPECTED_SHA256
    assert binding["coverage"] == {"surface_count": 6, "bound_count": 6, "complete": True}
    assert set(binding["regions"]) == set(REGIONS)
    assert binding["regions"]["support"]["selected_tags"] == [2]
    assert binding["regions"]["load"]["selected_tags"] == [4]
    assert binding["cad_volume_mm3"] == pytest.approx(5129.38613642268, rel=1e-12)


def test_ftc11_binding_negative_cases_are_rejected():
    analysis = analyze_step(DEFAULT_STEP)
    report = binding_negative_cases(analysis)
    assert report
    assert all(case["status"] == "passed" for case in report.values())
    assert {"wrong_sha256", "missing_load_surface", "ambiguous_load_surface"} <= set(report)


def test_ftc11_missing_surface_and_duplicate_candidate_fail_directly():
    analysis = analyze_step(DEFAULT_STEP)
    binding = bind_external_case(analysis)
    load_tag = binding["regions"]["load"]["selected_tags"][0]

    missing = copy.deepcopy(analysis)
    missing["surfaces"] = [surface for surface in missing["surfaces"] if surface["tag"] != load_tag]
    with pytest.raises(ValueError):
        bind_external_case(missing)

    ambiguous = copy.deepcopy(analysis)
    surface = next(item for item in ambiguous["surfaces"] if item["tag"] == load_tag)
    ambiguous["surfaces"].append({**surface, "tag": max(item["tag"] for item in ambiguous["surfaces"]) + 1})
    with pytest.raises(ValueError):
        bind_external_case(ambiguous)


@pytest.mark.parametrize("pressure", [0.0, -1.0, float("nan"), float("inf")])
def test_ftc11_invalid_pressure_is_rejected(pressure):
    with pytest.raises(ValueError):
        validate_pressure(pressure)


@pytest.mark.parametrize("sizes", [(1.0, 1.0), (0.0, 0.5), (1.0, -0.5), (1.0, float("nan"))])
def test_ftc11_invalid_mesh_sizes_are_rejected(sizes):
    with pytest.raises(ValueError):
        validate_mesh_sizes(*sizes)


def _verify_sha256sums(output):
    lines = (output / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert lines
    for line in lines:
        expected, relative = line.split("  ", 1)
        path = output / relative
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected


def test_ftc11_end_to_end_smoke(tmp_path):
    output = tmp_path / "evidence"
    report = run(output)
    assert report["status"] == "passed"
    assert report["protocol_version"] == "1.1"
    assert report["protocol_sha256"] == digest(PROTOCOL)
    assert report["step_sha256"] == EXPECTED_SHA256
    assert report["summary"] == {
        "semantic_regions": 6,
        "tetrahedra": report["mesh"]["generation"]["tetrahedra"],
        "negative_cases": len(report["negative"]),
        "all_expected_failures_observed": True,
    }
    assert report["mesh"]["audit_status"] == "passed"
    assert report["mesh"]["metrics"]["volume_relative_error"] <= 0.005
    assert report["cross_solver"]["status"] == "passed"
    assert max(report["cross_solver"]["relative_differences"].values()) <= 1e-5
    assert all(case["status"] == "passed" for case in report["negative"].values())
    for relative in (
        "geometry.step", "geometry.json", "cad-binding.json", "mesh.msh",
        "mesh-audit.json", "scikit-result.json", "calculix/job.inp",
        "calculix/job.dat", "calculix/result.json", "report.json", "SHA256SUMS",
    ):
        assert (output / relative).is_file()
    assert json.loads((output / "report.json").read_text())["status"] == "passed"
    _verify_sha256sums(output)
