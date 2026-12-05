"""Freeze Phase 6 physics solver, adaptive benchmarks, and evidence."""

import argparse
from hashlib import sha256
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

import numpy as np

from .runtime.files import atomic_write_json


ROOT = Path(__file__).resolve().parent.parent


def write_json(path: Path, data):
    atomic_write_json(path, data)


def run_command(root: Path, log: list[dict], *arguments):
    command = [sys.executable, *map(str, arguments)]
    environment = {"PYTHONDONTWRITEBYTECODE": "1"}
    started = time.monotonic()
    result = subprocess.run(command, cwd=root / "source", capture_output=True,
                            env=os.environ | environment, encoding="utf-8", errors="replace")
    log.append({"argv": command, "cwd": "source", "environment_overrides": environment,
                "exit_code": result.returncode, "elapsed_s": round(time.monotonic() - started, 6),
                "stdout": result.stdout, "stderr": result.stderr})
    return result


def archive(root: Path):
    root.mkdir(parents=True)
    for directory in ("mesh_agent", "scripts", "tests"):
        shutil.copytree(ROOT / directory, root / "source" / directory,
                        ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("requirements.txt", "docs/PHYSICS_PROTOCOL.md", "docs/PHASE6_REPORT.md"):
        source = ROOT / name
        if source.is_file():
            destination = root / "source" / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)

    packages = {package.metadata["Name"]: package.version for package in metadata.distributions()}
    write_json(root / "environment.json", {"python": platform.python_version(), "platform": platform.platform(),
                                           "architecture": platform.machine(), "packages": packages})
    (root / "environment.lock.txt").write_text(
        "".join(f"{name}=={version}\n" for name, version in sorted(packages.items(), key=lambda item: item[0].lower())),
        encoding="utf-8",
    )

    commands = []
    tests = run_command(root, commands, "-m", "unittest", "discover", "-s", "tests", "-v")
    benchmark = run_command(root, commands, "-m", "scripts.physics_benchmark", "--output", "../benchmark")
    benchmark_root = root / "benchmark"
    summary = json.loads((benchmark_root / "summary.json").read_text(encoding="utf-8"))
    cases = summary.get("cases", {})
    convergence = all(
        case["uniform"][-1]["l2_error"] < case["uniform"][0]["l2_error"]
        and case["adaptive"][-1]["l2_error"] < case["adaptive"][0]["l2_error"]
        for case in cases.values()
    )
    boundary = all(case.get("boundary_mapping_preserved") for case in cases.values())
    estimator_values = []
    error_values = []
    for case in cases.values():
        for record in case["adaptive"] + case["uniform"]:
            estimator_values.append(record["estimator"])
            error_values.append(record["l2_error"])
    correlation = float(np.corrcoef(estimator_values, error_values)[0, 1]) if len(estimator_values) >= 3 else 0.0
    gates = {
        "G1": tests.returncode == 0 and benchmark.returncode == 0 and convergence,
        "G2": boundary and all(
            abs(case["adaptive"][-1]["area_mm2"] - case["adaptive"][0]["area_mm2"]) < 1e-8
            for case in cases.values()
        ),
        "G3": correlation > 0.8,
        "G4": bool(cases) and all(case.get("matched_comparison") for case in cases.values())
              and all("solve_time_s" in record for case in cases.values() for record in case["adaptive"] + case["uniform"]),
        "G5": (root / "source/docs/PHASE6_REPORT.md").is_file()
              and summary.get("linear_elasticity") == "NOT RUN" and summary.get("cfd") == "NOT RUN",
    }
    gates = {gate: "PASS" if passed else "FAIL" for gate, passed in gates.items()}
    result = {
        "scope": "Phase 6 Poisson manufactured-solution mesh benchmark",
        "status": "passed" if all(value == "PASS" for value in gates.values()) else "failed",
        "gates": gates,
        "tests": {"return_code": tests.returncode},
        "benchmark": {"return_code": benchmark.returncode, "cases": list(cases),
                      "estimator_error_pearson": correlation,
                      "conclusion": summary.get("conclusion")},
        "linear_elasticity": "NOT RUN",
        "cfd": "NOT RUN",
    }
    write_json(root / "summary.json", result)
    write_json(root / "commands.json", commands)

    files = sorted(path for path in root.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    (root / "SHA256SUMS").write_text(
        "".join(f"{sha256(path.read_bytes()).hexdigest()}  {path.relative_to(root).as_posix()}\n" for path in files),
        encoding="utf-8",
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new archive directory")
    args = parser.parse_args()
    try:
        summary = archive(args.output.resolve())
    except OSError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"{summary['status']}: {args.output / 'summary.json'}")
    return int(summary["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
