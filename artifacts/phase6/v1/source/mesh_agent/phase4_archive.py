"""Freeze the Phase 4 benchmark, dataset, baselines, and acceptance evidence."""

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
    for name in ("requirements.txt", "docs/EVALUATION_PROTOCOL.md", "docs/PHASE4_REPORT.md"):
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
    benchmark = run_command(root, commands, "-m", "scripts.benchmark", "--output", "../benchmark",
                            "--repeats", "2", "--seed", "1")
    benchmark_root = root / "benchmark"
    summary = json.loads((benchmark_root / "summary.json").read_text(encoding="utf-8"))
    catalog = json.loads((benchmark_root / "catalog.json").read_text(encoding="utf-8"))
    dataset_lines = (benchmark_root / "datasets/trajectories.jsonl").read_text(encoding="utf-8").splitlines()
    correlations = summary["parameter_response"]
    measurable = (
        correlations["global_size_vs_triangles"]["pearson"] is not None
        and abs(correlations["global_size_vs_triangles"]["pearson"]) > 0.1
        and correlations["local_size_vs_min_shape_quality"]["pearson"] is not None
        and abs(correlations["local_size_vs_min_shape_quality"]["pearson"]) > 0.1
    )
    gates = {
        "G1": catalog.get("version") == "v1.0" and catalog.get("config_sha256")
              and catalog.get("leakage_check", {}).get("passed") is True,
        "G2": benchmark.returncode == 0 and summary.get("status") == "passed"
              and len(summary.get("metrics", {})) == 5
              and summary["metrics"]["fixed"]["success_rate"] < 1.0,
        "G3": bool(dataset_lines) and summary.get("sampled_replay", {}).get("status") == "passed",
        "G4": measurable,
        "G5": tests.returncode == 0 and (root / "source/docs/EVALUATION_PROTOCOL.md").is_file(),
    }
    gates = {gate: "PASS" if passed else "FAIL" for gate, passed in gates.items()}
    result = {
        "scope": "Phase 4 frozen planar benchmark and trajectory dataset",
        "status": "passed" if all(value == "PASS" for value in gates.values()) else "failed",
        "gates": gates,
        "tests": {"return_code": tests.returncode},
        "benchmark": {"return_code": benchmark.returncode, "dataset_records": len(dataset_lines),
                      "sampled_replay": summary.get("sampled_replay"),
                      "parameter_response": correlations},
        "real_llm_only": "NOT RUN",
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
