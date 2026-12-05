"""Cross-check the Phase 8 archive with CalculiX C3D4 solves."""

import argparse
import json
from pathlib import Path
import platform
import re

import meshio
import numpy as np

from .calculix import find_ccx, solve_static
from .static_milestone import CASES, digest, require, write_json

COMPARE_TOL = 1e-5


def _relative_difference(actual, expected):
    return abs(actual - expected) / abs(expected)


def _version(stdout):
    match = re.search(r"CalculiX Version\s+([0-9.]+)", stdout)
    return match.group(1) if match else "unknown"


def run(archive, output, executable=None, timeout=300):
    archive = Path(archive)
    output = Path(output)
    source_report = archive / "report.json"
    original = json.loads(source_report.read_text(encoding="utf-8"))
    require(original["status"] == "passed" and original["spec"]["radii_mm"] == CASES,
            "Expected a passing Phase 8 archive with the benchmark geometries")
    output.mkdir(parents=True)
    report = {
        "status": "failed",
        "source_report_sha256": digest(source_report),
        "method": "CalculiX C3D4 with consistent nodal surface loads",
        "comparison_relative_tolerance": COMPARE_TOL,
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "meshio": meshio.__version__, "numpy": np.__version__,
            "ccx": find_ccx(executable),
        },
        "cases": {},
    }
    try:
        for name, radius in CASES.items():
            case = {"step_sha256": original["cases"][name]["step_sha256"], "levels": {}}
            report["cases"][name] = case
            for level, expected in original["cases"][name]["levels"].items():
                mesh_path = archive / name / f"{level}.msh"
                require(digest(mesh_path) == expected["mesh_sha256"],
                        f"Archived mesh hash mismatch for {name}/{level}")
                result, metadata, stdout = solve_static(
                    mesh_path, radius, output / name / level, executable, timeout,
                )
                fields = ["end_mean_ux_mm"]
                if radius:
                    fields.append("annulus_mean_sigma_xx_mpa")
                differences = {field: _relative_difference(result[field], expected[field])
                               for field in fields}
                require(all(value <= COMPARE_TOL for value in differences.values()),
                        f"CalculiX differs from scikit-fem for {name}/{level}: {differences}")
                require(result["relative_force_residual"] < 1e-6 and
                        result["relative_moment_residual"] < 1e-6,
                        f"CalculiX balance check failed for {name}/{level}")
                case["levels"][level] = {
                    "result": result, "metadata": metadata,
                    "relative_difference_vs_scikit_fem": differences,
                    "ccx_version": _version(stdout),
                }
        report["status"] = "passed"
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
        report = run(args.archive, args.output, args.ccx, args.timeout)
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"CalculiX cross-check passed: {args.output}")


if __name__ == "__main__":
    main()
