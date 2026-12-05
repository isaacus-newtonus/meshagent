"""Freeze Phase 5 environment, DQN training, evaluations, and evidence."""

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
    for directory in ("mesh_agent", "scripts", "tests", "configs/rl"):
        shutil.copytree(ROOT / directory, root / "source" / directory,
                        ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("requirements.txt", "docs/RL_PROTOCOL.md", "docs/PHASE5_REPORT.md"):
        source = ROOT / name
        if source.is_file():
            destination = root / "source" / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
    baseline_candidates = (
        ROOT / "phase4_baseline.json",
        ROOT / "artifacts/phase4/v1/benchmark/summary.json",
    )
    baseline = next((path for path in baseline_candidates if path.is_file()), None)
    if baseline is not None:
        shutil.copyfile(baseline, root / "phase4_baseline.json")
        shutil.copyfile(baseline, root / "source" / "phase4_baseline.json")

    packages = {package.metadata["Name"]: package.version for package in metadata.distributions()}
    write_json(root / "environment.json", {"python": platform.python_version(), "platform": platform.platform(),
                                           "architecture": platform.machine(), "packages": packages})
    (root / "environment.lock.txt").write_text(
        "".join(f"{name}=={version}\n" for name, version in sorted(packages.items(), key=lambda item: item[0].lower())),
        encoding="utf-8",
    )

    commands = []
    tests = run_command(root, commands, "-m", "unittest", "discover", "-s", "tests", "-v")
    experiment = run_command(root, commands, "-m", "scripts.train_rl", "--output", "../experiment",
                             "--seeds", "1", "7", "42", "--episodes", "300", "--eval-episodes", "10",
                             "--ablation-episodes", "150", "--baseline-summary", "../phase4_baseline.json")
    experiment_root = root / "experiment"
    summary = json.loads((experiment_root / "summary.json").read_text(encoding="utf-8"))
    baseline_quality = max(
        data["metrics"]["min_shape_quality"]["mean"]
        for data in summary["phase4_baseline_test"].values()
    )
    rl_quality = summary["rl_test"]["mean_min_shape_quality"]
    gates = {
        "G1": tests.returncode == 0 and summary.get("status") == "completed",
        "G2": len(summary.get("seeds", [])) == 3 and summary.get("selected_seed_by_validation") in {1, 7, 42},
        "G3": summary.get("rl_test", {}).get("runs") == 60 and len(summary.get("phase4_baseline_test", {})) == 5,
        "G4": all(key in summary.get("rl_test", {}) for key in
                  ("success_rate", "mean_min_shape_quality", "mean_triangles", "mean_steps")),
        "G5": rl_quality < baseline_quality and (root / "source/docs/PHASE5_REPORT.md").is_file(),
    }
    gates = {gate: "PASS" if passed else "FAIL" for gate, passed in gates.items()}
    result = {
        "scope": "Phase 5 discrete DQN mesh decision",
        "status": "passed" if all(value == "PASS" for value in gates.values()) else "failed",
        "gates": gates,
        "tests": {"return_code": tests.returncode},
        "experiment": {"return_code": experiment.returncode, "selected_seed": summary.get("selected_seed_by_validation"),
                       "rl_test": summary.get("rl_test"), "best_baseline_quality": baseline_quality,
                       "ablations": summary.get("ablations"), "training_cost": summary.get("training_cost")},
        "conclusion": "RL did not outperform the strongest Phase 4 baseline on test quality.",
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
