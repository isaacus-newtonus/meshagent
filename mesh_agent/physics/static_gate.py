"""Formal Phase 8 gate with positive solves and injected failure cases."""

import argparse
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess

import meshio
import numpy as np

from .calculix import (
    extract_results, find_ccx, run_ccx, solve_static, validate_static_input,
    write_static_input,
)
from .static_milestone import digest, require, write_json

CROSS_SOLVER_TOL = 1e-5
BALANCE_TOL = 1e-3
BAR_ERROR_TOL = 0.01
NEGATIVE_CASES = (
    "unit_error", "empty_group", "underconstraint", "missing_result",
    "timeout", "solver_warning", "swapped_load_support",
)


def _relative_difference(actual, expected):
    return abs(actual - expected) / abs(expected)


def _version(stdout):
    match = re.search(r"CalculiX Version\s+([0-9.]+)", stdout)
    return match.group(1) if match else "unknown"


def _replace_nset_members(deck, name):
    lines = deck.read_text(encoding="utf-8").splitlines()
    output = []
    skipping = False
    for line in lines:
        if line.strip().upper().startswith("*NSET"):
            skipping = line.strip().upper() == f"*NSET, NSET={name.upper()}"
        elif line.strip().startswith("*"):
            skipping = False
        if not skipping:
            output.append(line)
    deck.write_text("\n".join(output) + "\n", encoding="utf-8")


def _expect_failure(name, action, report):
    try:
        action()
    except (OSError, ValueError, TimeoutError, subprocess.SubprocessError) as error:
        report[name] = {
            "status": "passed", "expected": "failure",
            "error_type": type(error).__name__, "error": str(error),
        }
    else:
        report[name] = {"status": "failed", "expected": "failure",
                        "error": "fault was accepted"}


def _run_positive(archive, output, executable, timeout, original):
    results = {}
    for name, level, radius in (("bar", "coarse", 0.0), ("plate-r4", "coarse", 4.0)):
        mesh_path = archive / name / f"{level}.msh"
        expected = original["cases"][name]["levels"][level]
        require(digest(mesh_path) == expected["mesh_sha256"],
                f"Archived mesh hash mismatch for {name}/{level}")
        result, metadata, stdout = solve_static(
            mesh_path, radius, output / name, executable, timeout,
        )
        fields = ["end_mean_ux_mm"]
        if radius:
            fields.append("annulus_mean_sigma_xx_mpa")
        differences = {field: _relative_difference(result[field], expected[field])
                       for field in fields}
        require(max(differences.values()) <= CROSS_SOLVER_TOL,
                f"Cross-solver mismatch for {name}: {differences}")
        require(result["relative_force_residual"] < BALANCE_TOL and
                result["relative_moment_residual"] < BALANCE_TOL,
                f"Balance mismatch for {name}")
        if not radius:
            require(result["relative_analytic_error"] <= BAR_ERROR_TOL,
                    f"Analytic mismatch for {name}")
        results[name] = {
            "status": "passed", "result": result, "metadata": metadata,
            "relative_difference_vs_scikit_fem": differences,
            "ccx_version": _version(stdout),
        }
    return results


def _run_negative(archive, output, executable, timeout):
    report = {}
    source_mesh = archive / "bar/coarse.msh"
    valid_deck = output / "valid.inp"
    write_static_input(source_mesh, valid_deck, 0.0)

    unit_deck = output / "unit-error.inp"
    shutil.copyfile(valid_deck, unit_deck)
    unit_lines = unit_deck.read_text(encoding="utf-8").splitlines()
    elastic_index = next(i for i, line in enumerate(unit_lines)
                         if line.strip().upper() == "*ELASTIC")
    unit_lines[elastic_index + 1] = "210000000, 0.3"
    unit_deck.write_text("\n".join(unit_lines) + "\n", encoding="utf-8")
    _expect_failure("unit_error", lambda: validate_static_input(unit_deck, 0.0), report)

    empty_deck = output / "empty-group.inp"
    shutil.copyfile(valid_deck, empty_deck)
    _replace_nset_members(empty_deck, "LOAD_END")
    _expect_failure("empty_group", lambda: validate_static_input(empty_deck, 0.0), report)

    under_deck = output / "underconstraint.inp"
    shutil.copyfile(valid_deck, under_deck)
    under_deck.write_text(
        under_deck.read_text(encoding="utf-8").replace("Z_MIN, 3, 3\n", ""),
        encoding="utf-8",
    )
    _expect_failure("underconstraint", lambda: validate_static_input(under_deck, 0.0), report)

    missing_dir = output / "missing-result"
    solve_static(source_mesh, 0.0, missing_dir, executable, timeout)
    dat_path = missing_dir / "job.dat"
    dat_path.write_text("no result tables\n", encoding="utf-8")
    _expect_failure("missing_result", lambda: extract_results(source_mesh, 0.0, dat_path), report)

    timeout_dir = output / "timeout"
    timeout_dir.mkdir()
    sleeper = timeout_dir / "sleeper"
    sleeper.write_text("#!/bin/sh\nsleep 5\n", encoding="utf-8")
    sleeper.chmod(0o755)
    _expect_failure("timeout", lambda: run_ccx(valid_deck, timeout_dir, sleeper, 0.1), report)

    warning_dir = output / "solver-warning"
    warning_dir.mkdir()
    warning = warning_dir / "warning"
    warning.write_text("#!/bin/sh\necho '*WARNING injected gate warning'\nexit 0\n",
                       encoding="utf-8")
    warning.chmod(0o755)
    _expect_failure("solver_warning", lambda: run_ccx(valid_deck, warning_dir, warning, 5), report)

    swapped_mesh = output / "swapped.msh"
    names = {b'"fixed_end"': b'"load_end"', b'"load_end"': b'"fixed_end"'}
    payload, count = re.subn(rb'"(?:fixed_end|load_end)"', lambda m: names[m[0]],
                             source_mesh.read_bytes())
    require(count == 2, "Failed to inject swapped physical groups")
    swapped_mesh.write_bytes(payload)
    _expect_failure("swapped_load_support",
                    lambda: write_static_input(swapped_mesh, output / "swapped.inp", 0.0),
                    report)
    return report


def run(archive, output, executable=None, timeout=300):
    archive = Path(archive)
    output = Path(output)
    source_report = archive / "report.json"
    original = json.loads(source_report.read_text(encoding="utf-8"))
    require(original["status"] == "passed", "Expected a passing Phase 8 source archive")
    output.mkdir(parents=True)
    report = {
        "status": "failed",
        "phase": 8,
        "gate": "deterministic_static_simulation",
        "source_report_sha256": digest(source_report),
        "thresholds": {
            "cross_solver_relative_tolerance": CROSS_SOLVER_TOL,
            "balance_relative_tolerance": BALANCE_TOL,
            "bar_analytic_relative_tolerance": BAR_ERROR_TOL,
        },
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "meshio": meshio.__version__, "numpy": np.__version__,
            "ccx": find_ccx(executable),
        },
        "positive": {}, "negative": {},
    }
    try:
        report["positive"] = _run_positive(archive, output, executable, timeout, original)
        report["negative"] = _run_negative(archive, output, executable, timeout)
        failed = [name for name, case in report["negative"].items()
                  if case["status"] != "passed"]
        require(not failed, f"Injected faults were not rejected: {failed}")
        require(set(report["negative"]) == set(NEGATIVE_CASES),
                "Phase 8 negative-case coverage is incomplete")
        report["status"] = "passed"
        report["summary"] = {
            "positive_cases": len(report["positive"]),
            "negative_cases": len(report["negative"]),
            "all_expected_failures_observed": True,
        }
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        write_json(output / "report.json", report)
        sums = []
        for path in sorted(output.rglob("*")):
            if path.is_file() and path.name != "SHA256SUMS":
                sums.append(f"{digest(path)}  {path.relative_to(output)}")
        (output / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=Path("artifacts/phase8/v1"))
    parser.add_argument("--output", required=True, type=Path, help="New output directory")
    parser.add_argument("--ccx", help="Path to the CalculiX ccx executable")
    parser.add_argument("--timeout", type=float, default=300)
    args = parser.parse_args()
    try:
        run(args.archive, args.output, args.ccx, args.timeout)
    except (OSError, ValueError, TimeoutError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 8 gate passed: {args.output}")


if __name__ == "__main__":
    main()
