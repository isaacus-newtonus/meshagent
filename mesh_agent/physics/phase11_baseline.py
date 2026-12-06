"""Phase 11 WP2 uniform/geometric baselines and stress-recovery diagnostics."""

import argparse
import json
import math
from pathlib import Path
import platform
import subprocess
import sys
import time

import gmsh
import meshio
import numpy as np

from .calculix import find_ccx, parse_dat
from .phase11_indicator import element_stress_tensor, stress_recovery_indicator
from .phase11_reference import (
    TARGET_TOLERANCES, digest, generate_mesh, require, solve_level, write_json,
    write_sha256sums,
)
from .static_milestone import bind_cad, load_step

PROTOCOL_VERSION = "1.1"
CASES = ("plate-r4", "plate-r6")
STRATEGIES = ("uniform", "geometric")
SIZES_MM = (2.6, 1.8, 1.25, 0.85, 0.75)


def level_name(size):
    return f"h{size:g}".replace(".", "p")


def generate_uniform_mesh(step, path, radius, size):
    """Generate a constant-target-size tetrahedral mesh without a size field."""
    solid, surfaces = load_step(step)
    binding = bind_cad(solid, surfaces, radius)
    groups = {name: [face["tag"]] for name, face in binding.items()}
    gmsh.model.addPhysicalGroup(3, [solid], name="solid")
    for name, tags in groups.items():
        gmsh.model.addPhysicalGroup(2, tags, name=name)
    options = {
        "General.NumThreads": 1,
        "Mesh.Algorithm3D": 1,
        "Mesh.ElementOrder": 1,
        "Mesh.RecombineAll": 0,
        "Mesh.MeshSizeMin": size,
        "Mesh.MeshSizeMax": size,
        "Mesh.MeshSizeFromPoints": 0,
        "Mesh.MeshSizeFromCurvature": 0,
        "Mesh.MeshSizeExtendFromBoundary": 0,
        "Mesh.Optimize": 1,
        "Mesh.MshFileVersion": 4.1,
    }
    for option, value in options.items():
        gmsh.option.setNumber(option, value)
    gmsh.option.setNumber("Mesh.Binary", 1)
    gmsh.model.mesh.generate(3)
    gmsh.write(str(path))
    gmsh.model.remove()
    return binding


def run_worker(args):
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("Mesh.RandomSeed", 1)
    try:
        mesh_path = Path(args.mesh)
        workdir = Path(args.workdir)
        mesh_path.parent.mkdir(parents=True, exist_ok=True)
        generator = generate_uniform_mesh if args.strategy == "uniform" else generate_mesh
        record, mesh, binding, _ = solve_level(
            Path(args.step), mesh_path, args.radius, args.size, workdir,
            find_ccx(args.ccx), args.timeout, mesh_generator=generator,
            require_integration_gate=False,
        )
        del mesh, binding
        data = meshio.gmsh.read(mesh_path)
        tetrahedra = data.cells_dict["tetra"]
        vertices = data.points[tetrahedra]
        determinant = np.linalg.det(
            (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1),
        )
        stress = element_stress_tensor(parse_dat(workdir / "job.dat")["stresses"], tetrahedra)
        _, indicator = stress_recovery_indicator(
            data.points, tetrahedra, determinant, stress,
        )
        record["level"] = args.level
        record["strategy"] = args.strategy
        record["indicator"] = indicator
        result_path = workdir / "result.json"
        payload = json.loads(result_path.read_text(encoding="utf-8"))
        payload["indicator"] = indicator
        write_json(result_path, payload)
        print(json.dumps(record, allow_nan=False))
    finally:
        gmsh.finalize()


def evaluate_accuracy(record, reference_summary):
    accuracy = {}
    for field, tolerance in TARGET_TOLERANCES.items():
        reference = reference_summary[field]
        value = float(record["targets"][field])
        expected = float(reference["reference_value"])
        require(math.isfinite(value) and math.isfinite(expected) and expected != 0,
                f"Invalid target value for {field}")
        error = abs(value - expected) / abs(expected)
        integration_uncertainty = (
            float(record["integration"]["stress_refinement_delta"])
            if field == "annulus_mean_sigma_xx_mpa" else 0.0
        )
        integration_gates_passed = (
            all(record["integration"]["gates"].values())
            if field == "annulus_mean_sigma_xx_mpa" else True
        )
        margin = error + float(reference["reference_uncertainty"]) + integration_uncertainty
        accuracy[field] = {
            "relative_error": float(error),
            "reference_uncertainty": float(reference["reference_uncertainty"]),
            "integration_uncertainty": integration_uncertainty,
            "integration_gates_passed": bool(integration_gates_passed),
            "decision_margin": float(margin),
            "tolerance": float(tolerance),
            "accuracy_met": bool(margin <= tolerance and integration_gates_passed),
        }
    accuracy["all_targets_met"] = all(accuracy[field]["accuracy_met"] for field in TARGET_TOLERANCES)
    return accuracy


def run_level(case, strategy, size, case_dir, step, executable, timeout):
    level = level_name(size)
    level_dir = case_dir / strategy / level
    level_dir.mkdir(parents=True)
    mesh_path = level_dir / "mesh.msh"
    workdir = level_dir / "solver"
    command = [
        sys.executable, "-m", "mesh_agent.physics.phase11_baseline", "--worker",
        "--step", str(step), "--mesh", str(mesh_path), "--workdir", str(workdir),
        "--radius", "4.0" if case == "plate-r4" else "6.0",
        "--size", str(size), "--strategy", strategy, "--level", level,
        "--timeout", str(timeout),
    ]
    if executable:
        command.extend(["--ccx", executable])
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout + 60,
        )
    except subprocess.TimeoutExpired as error:
        stdout = error.stdout or ""
        stderr = error.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        (level_dir / "worker.stdout").write_text(stdout, encoding="utf-8")
        (level_dir / "worker.stderr").write_text(stderr, encoding="utf-8")
        failure = {
            "status": "failed", "case": case, "strategy": strategy,
            "level": level, "global_size_mm": float(size),
            "error": f"Worker exceeded {timeout + 60} seconds",
            "subprocess_wall_time_s": float(time.perf_counter() - started),
        }
        write_json(level_dir / "failure.json", failure)
        return failure
    wall_time = float(time.perf_counter() - started)
    (level_dir / "worker.stdout").write_text(completed.stdout, encoding="utf-8")
    (level_dir / "worker.stderr").write_text(completed.stderr, encoding="utf-8")
    if completed.returncode != 0:
        failure = {
            "status": "failed", "case": case, "strategy": strategy,
            "level": level, "global_size_mm": float(size),
            "error": completed.stderr.strip()[-2000:],
            "returncode": int(completed.returncode),
            "subprocess_wall_time_s": wall_time,
        }
        write_json(level_dir / "failure.json", failure)
        return failure
    try:
        record = json.loads(completed.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as error:
        failure = {
            "status": "failed", "case": case, "strategy": strategy,
            "level": level, "global_size_mm": float(size),
            "error": f"Worker returned invalid JSON: {error}",
            "subprocess_wall_time_s": wall_time,
        }
        write_json(level_dir / "failure.json", failure)
        return failure
    record["status"] = "passed"
    record["cost"]["subprocess_wall_time_s"] = wall_time
    write_json(level_dir / "worker.json", record)
    return record


def indicator_error_correlation(records):
    points = []
    for record in records:
        if record.get("status") != "passed":
            continue
        indicator = float(record["indicator"]["relative_indicator"])
        ratio = max(
            float(record["accuracy"][field]["decision_margin"]) / float(tolerance)
            for field, tolerance in TARGET_TOLERANCES.items()
        )
        if indicator > 0 and ratio > 0:
            points.append((math.log(indicator), math.log(ratio)))
    if len(points) < 2:
        return None
    array = np.asarray(points)
    if np.std(array[:, 0]) == 0 or np.std(array[:, 1]) == 0:
        return None
    return float(np.corrcoef(array[:, 0], array[:, 1])[0, 1])


def summarize_strategy(records, reference_summary):
    successful = [record for record in records if record.get("status") == "passed"]
    for record in successful:
        record["accuracy"] = evaluate_accuracy(record, reference_summary)
    ordered = sorted(successful, key=lambda record: record["global_size_mm"], reverse=True)
    passing = [record for record in ordered if record["accuracy"]["all_targets_met"]]
    first = passing[0] if passing else None

    pareto = []
    for record in ordered:
        cost = float(record["cost"]["subprocess_wall_time_s"])
        ratio = max(
            float(record["accuracy"][field]["decision_margin"]) / float(tolerance)
            for field, tolerance in TARGET_TOLERANCES.items()
        )
        dominated = False
        for other in ordered:
            if other is record:
                continue
            other_cost = float(other["cost"]["subprocess_wall_time_s"])
            other_ratio = max(
                float(other["accuracy"][field]["decision_margin"]) / float(tolerance)
                for field, tolerance in TARGET_TOLERANCES.items()
            )
            if other_cost <= cost and other_ratio <= ratio and (other_cost < cost or other_ratio < ratio):
                dominated = True
                break
        if not dominated:
            pareto.append(record["level"])

    return {
        "status": "passed" if len(successful) == len(records) else "failed",
        "accuracy_status": "passed" if first is not None else "not_passed",
        "first_passing_level": first["level"] if first is not None else None,
        "cost_to_pass_s": float(first["cost"]["subprocess_wall_time_s"]) if first else None,
        "pareto_levels": pareto,
        "indicator_error_log_correlation": indicator_error_correlation(successful),
        "records": records,
    }


def run_case(case, reference_report, reference_path, output, executable, timeout):
    case_dir = output / case
    case_dir.mkdir()
    source_step = reference_path.parent / case / "geometry.step"
    expected_hash = reference_report["cases"][case]["step_sha256"]
    require(digest(source_step) == expected_hash, f"WP1 STEP hash mismatch for {case}")
    step = case_dir / "geometry.step"
    step.write_bytes(source_step.read_bytes())
    reference_summary = reference_report["cases"][case]["summary"]

    strategies = {}
    all_records = []
    for strategy in STRATEGIES:
        records = []
        for size in SIZES_MM:
            record = run_level(case, strategy, size, case_dir, step, executable, timeout)
            records.append(record)
            all_records.append(record)
        strategies[strategy] = summarize_strategy(records, reference_summary)

    uniform_cost = strategies["uniform"]["cost_to_pass_s"]
    geometric_cost = strategies["geometric"]["cost_to_pass_s"]
    comparison = None
    if uniform_cost is not None and geometric_cost is not None:
        comparison = {
            "uniform_cost_to_pass_s": uniform_cost,
            "geometric_cost_to_pass_s": geometric_cost,
            "geometric_minus_uniform_s": float(geometric_cost - uniform_cost),
            "geometric_relative_change": float((geometric_cost - uniform_cost) / uniform_cost),
            "repeats": 1,
            "interpretation": "pilot descriptive comparison only",
        }
    report = {
        "status": "passed" if all(record.get("status") == "passed" for record in all_records) else "failed",
        "case": case,
        "step_sha256": digest(step),
        "strategies": strategies,
        "comparison": comparison,
        "run_count": len(all_records),
    }
    write_json(case_dir / "report.json", report)
    return report


def run(output, reference_path, ccx=None, timeout=300):
    output = Path(output)
    output.mkdir(parents=True)
    reference_path = Path(reference_path)
    reference_report = json.loads(reference_path.read_text(encoding="utf-8"))
    require(reference_report.get("status") == "passed", "WP1 reference report is not passing")
    protocol_path = Path(__file__).resolve().parents[2] / "docs" / "PHASE11_WP2_PROTOCOL.md"
    executable = find_ccx(ccx)
    report = {
        "status": "failed",
        "phase": 11,
        "work_package": "WP2 baselines and stress-recovery diagnostics",
        "protocol_version": PROTOCOL_VERSION,
        "protocol_sha256": digest(protocol_path) if protocol_path.is_file() else None,
        "reference_report_sha256": digest(reference_path),
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "gmsh": gmsh.__version__, "meshio": meshio.__version__,
            "numpy": np.__version__, "calculix": executable,
        },
        "spec": {
            "cases": CASES, "strategies": STRATEGIES, "sizes_mm": SIZES_MM,
            "target_tolerances": TARGET_TOLERANCES, "repeats": 1,
            "primary_cost": "isolated subprocess wall time",
            "indicator": "volume-weighted nodal stress recovery",
        },
        "cases": {},
    }
    try:
        for case in CASES:
            report["cases"][case] = run_case(
                case, reference_report, reference_path, output, executable, timeout,
            )
        expected_runs = len(CASES) * len(STRATEGIES) * len(SIZES_MM)
        actual_runs = sum(case["run_count"] for case in report["cases"].values())
        require(actual_runs == expected_runs, f"Expected {expected_runs} runs, found {actual_runs}")
        report["status"] = "passed" if all(
            case["status"] == "passed" for case in report["cases"].values()
        ) else "failed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        write_json(output / "report.json", report)
        write_sha256sums(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--reference", type=Path, default=Path("artifacts/phase11/v1/report.json"))
    parser.add_argument("--ccx")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--step", type=Path)
    parser.add_argument("--mesh", type=Path)
    parser.add_argument("--workdir", type=Path)
    parser.add_argument("--radius", type=float)
    parser.add_argument("--size", type=float)
    parser.add_argument("--strategy", choices=STRATEGIES)
    parser.add_argument("--level")
    args = parser.parse_args()
    try:
        if args.worker:
            require(all(value is not None for value in (
                args.step, args.mesh, args.workdir, args.radius, args.size,
                args.strategy, args.level,
            )), "Worker mode requires step, mesh, workdir, radius, size, strategy and level")
            run_worker(args)
            return
        require(args.output is not None, "--output is required")
        report = run(args.output, args.reference, args.ccx, args.timeout)
        require(report["status"] == "passed", "Phase 11 WP2 baseline report failed")
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 11 WP2 baseline check completed: {args.output}")


if __name__ == "__main__":
    main()
