"""Freeze the reference inputs, run Phase 1 acceptance and archive the evidence."""

import argparse
from dataclasses import asdict
from hashlib import sha256
from importlib import metadata
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

from .planar_mesher import DEFAULT_GENERATION_TIMEOUT_S
from .planar_evaluator import CASES


ROOT = Path(__file__).resolve().parent.parent
SCENARIOS = (
    ("rectangle", None, 960.0),
    ("single-hole", None, 960.0 - 16 * math.pi),
    ("double-hole", "left", 1560.0 - 32 * math.pi),
    ("double-hole", "right", 1560.0 - 32 * math.pi),
    ("l-shape", None, 624.0),
    ("narrow-gap", None, 635.2),
)
SOURCE_FILES = (
    "scripts/__init__.py", "scripts/phase1_archive.py", "scripts/meshagent.py", "scripts/mesh2d.py",
    "scripts/mesh2d_evaluation.py", "scripts/mesh_view.py", "requirements.txt",
    "tests/test_mesh2d.py", "tests/test_mesh_view.py",
)


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def read_report(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def configuration_hash(value):
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(canonical.encode("utf-8")).hexdigest()


def run_command(root, log, *arguments):
    command = [sys.executable, *map(str, arguments)]
    environment = {"PYTHONDONTWRITEBYTECODE": "1"}
    started = time.monotonic()
    result = subprocess.run(command, cwd=root / "source", capture_output=True,
                            env=os.environ | environment, encoding="utf-8", errors="replace")
    log.append({"argv": command, "cwd": "source", "environment_overrides": environment, "exit_code": result.returncode,
                "elapsed_s": round(time.monotonic() - started, 6),
                "stdout": result.stdout, "stderr": result.stderr})
    return result


def run_scenario(root, log, case, refine, reference_area):
    name = f"{case}-{refine}" if refine else case
    relative = Path("cases") / name
    folder = root / relative
    flags = ["--refine", refine] if refine else []
    executions = {}
    for run in ("first", "repeat"):
        executions[run] = run_command(root, log, "-m", "scripts.mesh2d", case, *flags, "--timeout",
                                      DEFAULT_GENERATION_TIMEOUT_S, "--output", Path("..") / relative / run)
    first_path = folder / "first" / "report.json"
    mesh_path = folder / "first" / "mesh.msh"
    report = read_report(first_path)
    audit = {}
    if mesh_path.is_file():
        result = run_command(root, log, "-m", "scripts.mesh2d_evaluation", case, Path("..") / relative / "first" / "mesh.msh", *flags)
        if result.stdout.strip():
            audit = json.loads(result.stdout)
            write_json(folder / "independent_readback.json", audit)

    expected = CASES[case]
    geometry = asdict(expected)
    config = {"case": case, "refine": refine, "generation_timeout_s": DEFAULT_GENERATION_TIMEOUT_S,
              "generator_settings": {key: value for key, value in report.get("generator", {}).items()
                                     if key not in {"gmsh", "python", "platform"}}}
    write_json(folder / "input.json", {"geometry": geometry, "geometry_sha256": configuration_hash(geometry),
                                     "configuration": config, "configuration_sha256": configuration_hash(config),
                                     "reference_area_mm2": reference_area})
    metrics = audit.get("metrics", {})
    valid = audit.get("status") == "passed"
    bytes_match = all((folder / "repeat" / file).is_file()
                      and (folder / "first" / file).is_file()
                      and (folder / "first" / file).read_bytes() == (folder / "repeat" / file).read_bytes()
                      for file in ("mesh.msh", "report.json"))
    checks = {
        "G1": valid and report["status"] == "passed" and set(metrics["boundaries"]) == set(expected.boundaries),
        "G2": valid and executions["first"].returncode == 0 and metrics["triangles"] > 0,
        "G3": valid and metrics["inverted_triangles"] == metrics["degenerate_triangles"] == 0
        and metrics["euler_characteristic"] == 1 - len(expected.holes) - len(expected.obstacles),
        "G4": valid and audit == {key: value for key, value in report.items() if key != "generator"}
        and abs(metrics["mesh_area_mm2"] - reference_area) <= audit["tolerances"]["analytic_area_mm2"],
        "G6": bytes_match and executions["repeat"].returncode == 0,
    }
    return {"name": name, "checks": checks, "triangles": metrics.get("triangles"),
            "area_mm2": metrics.get("mesh_area_mm2"), "mesh_sha256": audit.get("mesh_sha256")}


def archive(root):
    root.mkdir(parents=True)
    shutil.copytree(
        ROOT / "mesh_agent",
        root / "source" / "mesh_agent",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    for name in SOURCE_FILES:
        destination = root / "source" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, destination)

    packages = {pkg.metadata["Name"]: pkg.version for pkg in metadata.distributions()}
    write_json(root / "environment.json", {"python": platform.python_version(), "platform": platform.platform(),
                                          "architecture": platform.machine(), "packages": packages})
    (root / "environment.lock.txt").write_text(
        "".join(f"{name}=={version}\n" for name, version in sorted(packages.items(), key=lambda item: item[0].lower())),
        encoding="utf-8",
    )

    commands = []
    tests = run_command(root, commands, "-m", "unittest", "discover", "-s", "tests", "-v")
    scenarios = [run_scenario(root, commands, *scenario) for scenario in SCENARIOS]
    timeout = run_command(root, commands, "-m", "scripts.mesh2d", "rectangle", "--timeout", 0.001,
                          "--output", "../negative/timeout")
    timeout_dir = root / "negative" / "timeout"
    timeout_ok = (timeout.returncode == 1 and timeout_dir.is_dir()
                  and {entry.name for entry in timeout_dir.iterdir()} == {"report.json"}
                  and read_report(timeout_dir / "report.json").get("failure_code") == "generation_timeout")

    gates = {gate: all(scenario["checks"][gate] for scenario in scenarios) for gate in ("G1", "G2", "G3", "G4", "G6")}
    gates["G4"] = gates["G4"] and tests.returncode == 0
    gates["G5"] = tests.returncode == 0 and timeout_ok
    gates["G7"] = tests.returncode == 0 and all((root / "cases" / scene["name"] / "input.json").is_file()
                                               for scene in scenarios)
    gates = {gate: "PASS" if passed else "FAIL" for gate, passed in sorted(gates.items())}
    write_json(root / "commands.json", commands)
    summary = {"scope": "Phase 1 planar reference geometries", "status": "passed" if all(
        status == "PASS" for status in gates.values()) else "failed", "gates": gates, "scenarios": scenarios}
    write_json(root / "summary.json", summary)

    files = sorted(path for path in root.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    (root / "SHA256SUMS").write_text("".join(f"{sha256(path.read_bytes()).hexdigest()}  {path.relative_to(root).as_posix()}\n"
                                             for path in files), encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="new archive directory")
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
