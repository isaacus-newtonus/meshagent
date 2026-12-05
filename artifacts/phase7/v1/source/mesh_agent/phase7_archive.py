"""Freeze Phase 7 geometry, backends, industrial cases, and evidence."""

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
    for name in ("requirements.txt", "docs/INDUSTRIAL_PROTOCOL.md", "docs/PHASE7_REPORT.md"):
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
    benchmark = run_command(root, commands, "-m", "scripts.industrial_benchmark", "--output", "../benchmark")
    benchmark_root = root / "benchmark"
    summary = json.loads((benchmark_root / "summary.json").read_text(encoding="utf-8"))
    cases = summary.get("cases", {})
    step_cases = [case for case in cases.values() if case["case"]["geometry_kind"] == "step"]
    passed = [case for case in cases.values() if case["status"] == "passed"]
    gates = {
        "G1": tests.returncode == 0 and benchmark.returncode == 0
              and all(case["status"] == "passed" for case in step_cases if case["expected_success"]),
        "G2": bool(passed) and all(
            attempt["result"].get("metrics", {}).get("nonpositive_or_nonfinite_jacobians", 0) == 0
            and attempt["result"].get("metrics", {}).get("missing_boundary_faces", 0) == 0
            for case in passed for attempt in case["attempts"] if attempt["supported"]
        ),
        "G3": len(summary.get("capability_matrix", {})) >= 2
              and summary.get("expectation_rate") == 1.0,
        "G4": summary.get("expectation_rate") == 1.0
              and all(case.get("cost") for case in cases.values()),
        "G5": (root / "source/docs/PHASE7_REPORT.md").is_file()
              and summary.get("netgen") == "NOT RUN" and summary.get("snappyHexMesh") == "NOT RUN",
    }
    gates = {gate: "PASS" if passed_gate else "FAIL" for gate, passed_gate in gates.items()}
    result = {
        "scope": "Phase 7 industrial geometry and multi-backend contract",
        "status": "passed" if all(value == "PASS" for value in gates.values()) else "failed",
        "gates": gates,
        "tests": {"return_code": tests.returncode},
        "benchmark": {"return_code": benchmark.returncode, "case_count": len(cases),
                      "success_rate": summary.get("success_rate"),
                      "expectation_rate": summary.get("expectation_rate"),
                      "backends": list(summary.get("capability_matrix", {}))},
        "netgen": "NOT RUN",
        "snappyHexMesh": "NOT RUN",
        "production_note": summary.get("production_note"),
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
