"""Freeze Phase 3 agent protocol, tests, trajectories, and acceptance evidence."""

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
    for name in ("requirements.txt", "examples/phase3/single-hole.txt", "docs/PHASE3_REPORT.md"):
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
    write_json(root / "models/recovery.json", [
        {"strategy": "balanced", "rationale": "Start from validated defaults."},
        {"action": "increase_size", "rationale": "Reduce triangle count to satisfy the hard cap."},
    ])
    write_json(root / "models/illegal.json", [{"strategy": "invent", "rationale": "bad"}])

    commands = []
    tests = run_command(root, commands, "-m", "unittest", "discover", "-s", "tests", "-v")
    parsed = run_command(root, commands, "-m", "scripts.mesh_agent_run", "parse",
                         "--text-file", "examples/phase3/single-hole.txt", "--task-id", "phase3-success")
    if parsed.stdout.strip():
        write_json(root / "parsed_task.json", json.loads(parsed.stdout))
    success = run_command(root, commands, "-m", "scripts.mesh_agent_run", "run",
                          "--text-file", "examples/phase3/single-hole.txt", "--task-id", "phase3-success",
                          "--output", "../cases/success")
    recovery = run_command(root, commands, "-m", "scripts.mesh_agent_run", "run",
                           "--text", "生成单孔板网格，单元数不超过 300，最小质量至少 0.15",
                           "--task-id", "phase3-recovery", "--model", "scripted",
                           "--responses", "../models/recovery.json", "--max-generations", "3",
                           "--output", "../cases/recovery")
    budget = run_command(root, commands, "-m", "scripts.mesh_agent_run", "run",
                         "--text", "生成矩形网格，单元数不超过 1", "--task-id", "phase3-budget",
                         "--max-generations", "1", "--output", "../negative/budget")
    illegal = run_command(root, commands, "-m", "scripts.mesh_agent_run", "run",
                          "--text", "生成矩形网格", "--task-id", "phase3-illegal",
                          "--model", "scripted", "--responses", "../models/illegal.json",
                          "--output", "../negative/illegal")

    parsed_task = json.loads((root / "parsed_task.json").read_text(encoding="utf-8"))
    success_report = json.loads((root / "cases/success/report.json").read_text(encoding="utf-8"))
    recovery_report = json.loads((root / "cases/recovery/report.json").read_text(encoding="utf-8"))
    budget_report = json.loads((root / "negative/budget/report.json").read_text(encoding="utf-8"))
    illegal_report = json.loads((root / "negative/illegal/report.json").read_text(encoding="utf-8"))
    gates = {
        "G1": tests.returncode == 0 and parsed.returncode == 0 and parsed_task["case"] == "single-hole"
              and parsed_task["constraints"]["max_triangles"] == 20000,
        "G2": success.returncode == 0 and success_report.get("status") == "passed"
              and (root / "cases/success/mesh.msh").is_file(),
        "G3": recovery.returncode == 0 and recovery_report.get("status") == "passed"
              and len(recovery_report.get("attempts", [])) == 2
              and recovery_report["attempts"][0]["evaluation"]["status"] == "failed"
              and recovery_report["attempts"][1]["evaluation"]["status"] == "passed",
        "G4": budget.returncode == 1 and not (root / "negative/budget/mesh.msh").exists()
              and budget_report.get("best_candidate_id") is not None
              and illegal.returncode == 1 and illegal_report.get("error", {}).get("code") == "model_output_error"
              and not (root / "negative/illegal/trajectory.jsonl").exists(),
        "G5": tests.returncode == 0,
    }
    gates = {gate: "PASS" if passed else "FAIL" for gate, passed in gates.items()}
    summary = {
        "scope": "Phase 3 natural-language agent with model-independent controller",
        "status": "passed" if all(value == "PASS" for value in gates.values()) else "failed",
        "gates": gates,
        "tests": {"return_code": tests.returncode},
        "success": {"status": success_report.get("status"), "tool_calls": success_report.get("tool_calls")},
        "recovery": {"status": recovery_report.get("status"), "attempts": len(recovery_report.get("attempts", []))},
        "budget": {"return_code": budget.returncode, "best_candidate_id": budget_report.get("best_candidate_id")},
        "illegal_model": {"return_code": illegal.returncode, "error": illegal_report.get("error")},
    }
    write_json(root / "summary.json", summary)
    write_json(root / "commands.json", commands)

    files = sorted(path for path in root.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    (root / "SHA256SUMS").write_text(
        "".join(f"{sha256(path.read_bytes()).hexdigest()}  {path.relative_to(root).as_posix()}\n" for path in files),
        encoding="utf-8",
    )
    return summary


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
