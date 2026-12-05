"""Freeze Phase 2 tools, skills, runtime, tests, and replay evidence."""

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
    for name in ("requirements.txt", "examples/phase2/single-hole.json", "docs/PHASE2_REPORT.md"):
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

    negative_task = {
        "task_id": "phase2-negative",
        "case": "rectangle",
        "refine": None,
        "constraints": {"max_triangles": 1, "timeout_s": 30.0},
    }
    write_json(root / "negative" / "task.json", negative_task)

    commands = []
    tests = run_command(root, commands, "-m", "unittest", "discover", "-s", "tests", "-v")
    tools = run_command(root, commands, "-m", "scripts.mesh_skill", "tools")
    if tools.stdout.strip():
        write_json(root / "tools.json", json.loads(tools.stdout))
    run = run_command(root, commands, "-m", "scripts.mesh_skill", "run",
                      "examples/phase2/single-hole.json", "--output", "../cases/single-hole")
    replay = run_command(root, commands, "-m", "scripts.mesh_skill", "replay",
                         "../cases/single-hole/trajectory.jsonl", "--workspace", "../cases/single-hole-replay",
                         "--replay-log", "../cases/single-hole-replay/replay.jsonl")
    negative = run_command(root, commands, "-m", "scripts.mesh_skill", "run",
                           "../negative/task.json", "--output", "../negative/workspace", "--max-attempts", "2")

    run_report = json.loads((root / "cases/single-hole/report.json").read_text(encoding="utf-8"))
    replay_report = json.loads(replay.stdout) if replay.stdout.strip() else {"status": "failed"}
    negative_dir = root / "negative/workspace"
    candidate_count = len(list((negative_dir / "candidates").glob("candidate-*"))) if negative_dir.exists() else 0
    gates = {
        "G1": tests.returncode == 0 and tools.returncode == 0,
        "G2": run.returncode == 0 and run_report.get("status") == "passed"
              and (root / "cases/single-hole/mesh.msh").is_file(),
        "G3": negative.returncode == 1 and not (negative_dir / "mesh.msh").exists() and candidate_count >= 1,
        "G4": replay.returncode == 0 and replay_report.get("status") == "passed"
              and not replay_report.get("mismatches"),
        "G5": tests.returncode == 0,
    }
    gates = {gate: "PASS" if passed else "FAIL" for gate, passed in gates.items()}
    summary = {"scope": "Phase 2 local tools, skill, runtime, and trajectory replay",
               "status": "passed" if all(value == "PASS" for value in gates.values()) else "failed",
               "gates": gates, "tests": {"return_code": tests.returncode},
               "skill": {"status": run_report.get("status"), "attempts": len(run_report.get("attempts", []))},
               "replay": replay_report, "negative": {"return_code": negative.returncode,
                                                      "candidate_count": candidate_count}}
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
