"""Phase 11 WP3 stress-recovery-driven adaptive remeshing loop."""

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
from .phase11_baseline import evaluate_accuracy
from .phase11_indicator import element_stress_tensor, stress_recovery_indicator
from .phase11_reference import (
    TARGET_TOLERANCES, digest, generate_mesh, require, solve_level, write_json,
    write_sha256sums,
)
from .static_milestone import bind_cad, load_step

PROTOCOL_VERSION = "1.2"
CASES = ("plate-r4", "plate-r6")
INITIAL_SIZE_MM = 1.8
MAX_LEVELS = 4
MAX_TETRAHEDRA = 120_000
WALL_BUDGET_S = 180.0
SOLVER_TIMEOUT_S = 120
H_MIN_MM = 0.55
H_MAX_MM = 1.8
INDICATOR_QUANTILE = 0.50
SIZE_EXPONENT = 1.00
STAGNATION_RETRIES = 2
STAGNATION_TOLERANCE = 0.05


def size_field_from_indicator(points, tetrahedra, indicator, *, h_min=H_MIN_MM,
                              h_max=H_MAX_MM, quantile=INDICATOR_QUANTILE,
                              exponent=SIZE_EXPONENT):
    points = np.asarray(points, dtype=float)
    tetrahedra = np.asarray(tetrahedra, dtype=int)
    indicator = np.asarray(indicator, dtype=float)
    require(points.ndim == 2 and points.shape[1] == 3, "Invalid point array")
    require(tetrahedra.ndim == 2 and tetrahedra.shape[1] == 4,
            "Invalid tetrahedron array")
    require(indicator.shape == (len(tetrahedra),), "Indicator must match tetrahedron count")
    require(len(tetrahedra) > 0, "Size field requires at least one tetrahedron")
    require(np.all(np.isfinite(indicator) & (indicator >= 0)),
            "Size field requires finite nonnegative indicators")
    require(0 < h_min < h_max and 0 < quantile < 1 and exponent > 0,
            "Invalid size-field parameters")

    centers = points[tetrahedra].mean(axis=1)
    positive = indicator[indicator > 0]
    reference = float(np.quantile(positive, quantile)) if len(positive) else 1.0
    ratio = np.maximum(indicator / reference, 1e-12)
    sizes = np.clip(h_max * ratio**(-exponent), h_min, h_max)
    summary = {
        "reference_indicator": reference,
        "quantile": float(quantile),
        "exponent": float(exponent),
        "h_min_mm": float(h_min),
        "h_max_mm": float(h_max),
        "target_size_min_mm": float(sizes.min()),
        "target_size_mean_mm": float(sizes.mean()),
        "target_size_max_mm": float(sizes.max()),
        "refined_fraction": float(np.mean(sizes < h_max)),
        "point_count": int(len(centers)),
    }
    return centers, sizes, summary


def write_size_field(path, centers, sizes):
    payload = {"points": np.asarray(centers).tolist(), "sizes": np.asarray(sizes).tolist()}
    Path(path).write_text(
        json.dumps(payload, separators=(",", ":"), allow_nan=False) + "\n",
        encoding="utf-8",
    )


def load_size_field(path):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    centers = np.asarray(payload["points"], dtype=float)
    sizes = np.asarray(payload["sizes"], dtype=float)
    require(centers.ndim == 2 and centers.shape[1] == 3 and len(centers) > 0,
            "Size-field points are empty or invalid")
    require(sizes.shape == (len(centers),), "Size-field values must match points")
    require(np.all(np.isfinite(centers)) and np.all(np.isfinite(sizes)),
            "Size field contains nonfinite values")
    require(np.all((sizes >= H_MIN_MM) & (sizes <= H_MAX_MM)),
            "Size-field values are outside the frozen range")
    return centers, sizes


def generate_adaptive_mesh(step, path, radius, size, size_field_path):
    """Remesh from STEP using a list-based PostView scalar size field."""
    centers, sizes = load_size_field(size_field_path)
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
        "Mesh.MeshSizeMin": H_MIN_MM,
        "Mesh.MeshSizeMax": H_MAX_MM,
        "Mesh.MeshSizeFromPoints": 0,
        "Mesh.MeshSizeFromCurvature": 0,
        "Mesh.MeshSizeExtendFromBoundary": 0,
        "Mesh.Optimize": 1,
        "Mesh.MshFileVersion": 4.1,
    }
    for option, value in options.items():
        gmsh.option.setNumber(option, value)
    view = gmsh.view.add("adaptive_size_field")
    try:
        gmsh.view.addListData(
            view, "SP", len(centers), np.column_stack((centers, sizes)).ravel().tolist(),
        )
        post_view = gmsh.model.mesh.field.add("PostView")
        gmsh.model.mesh.field.setNumber(post_view, "ViewTag", view)
        distance = gmsh.model.mesh.field.add("Distance")
        gmsh.model.mesh.field.setNumbers(distance, "SurfacesList", groups["bore"])
        gmsh.model.mesh.field.setNumber(distance, "Sampling", 100)
        geometric = gmsh.model.mesh.field.add("Threshold")
        gmsh.model.mesh.field.setNumber(geometric, "InField", distance)
        gmsh.model.mesh.field.setNumber(geometric, "SizeMin", INITIAL_SIZE_MM * 0.52)
        gmsh.model.mesh.field.setNumber(geometric, "SizeMax", H_MAX_MM)
        gmsh.model.mesh.field.setNumber(geometric, "DistMin", 0)
        gmsh.model.mesh.field.setNumber(geometric, "DistMax", 2.0)
        combined = gmsh.model.mesh.field.add("Min")
        gmsh.model.mesh.field.setNumbers(combined, "FieldsList", [geometric, post_view])
        gmsh.model.mesh.field.setAsBackgroundMesh(combined)
        gmsh.option.setNumber("Mesh.Binary", 1)
        gmsh.model.mesh.generate(3)
        gmsh.write(str(path))
    finally:
        gmsh.view.remove(view)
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
        if args.size_field:
            generator = lambda step, path, radius, size: generate_adaptive_mesh(
                step, path, radius, size, args.size_field,
            )
        else:
            generator = generate_mesh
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
        indicator, indicator_summary = stress_recovery_indicator(
            data.points, tetrahedra, determinant, stress,
        )
        centers, sizes, field_summary = size_field_from_indicator(
            data.points, tetrahedra, indicator,
        )
        field_path = workdir.parent / "next-size-field.json"
        write_size_field(field_path, centers, sizes)
        record["level"] = args.level
        record["strategy"] = "adaptive"
        record["used_size_field"] = bool(args.size_field)
        record["indicator"] = indicator_summary
        record["next_size_field"] = {"file": field_path.name, **field_summary}
        result_path = workdir / "result.json"
        payload = json.loads(result_path.read_text(encoding="utf-8"))
        payload["indicator"] = indicator_summary
        payload["next_size_field"] = record["next_size_field"]
        write_json(result_path, payload)
        print(json.dumps(record, allow_nan=False))
    finally:
        gmsh.finalize()


def run_round(case, level, case_dir, step, executable, size_field=None):
    level_dir = case_dir / level
    level_dir.mkdir(parents=True)
    mesh_path = level_dir / "mesh.msh"
    workdir = level_dir / "solver"
    command = [
        sys.executable, "-m", "mesh_agent.physics.phase11_adaptive", "--worker",
        "--step", str(step), "--mesh", str(mesh_path), "--workdir", str(workdir),
        "--radius", "4.0" if case == "plate-r4" else "6.0",
        "--size", str(INITIAL_SIZE_MM), "--level", level,
        "--timeout", str(SOLVER_TIMEOUT_S),
    ]
    if size_field is not None:
        command.extend(["--size-field", str(size_field)])
    if executable:
        command.extend(["--ccx", executable])
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=SOLVER_TIMEOUT_S + 60,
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
            "status": "failed", "case": case, "level": level,
            "error": f"Worker exceeded {SOLVER_TIMEOUT_S + 60} seconds",
            "subprocess_wall_time_s": float(time.perf_counter() - started),
        }
        write_json(level_dir / "failure.json", failure)
        return failure
    wall_time = float(time.perf_counter() - started)
    (level_dir / "worker.stdout").write_text(completed.stdout, encoding="utf-8")
    (level_dir / "worker.stderr").write_text(completed.stderr, encoding="utf-8")
    if completed.returncode != 0:
        failure = {
            "status": "failed", "case": case, "level": level,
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
            "status": "failed", "case": case, "level": level,
            "error": f"Worker returned invalid JSON: {error}",
            "subprocess_wall_time_s": wall_time,
        }
        write_json(level_dir / "failure.json", failure)
        return failure
    record["status"] = "passed"
    record["cost"]["subprocess_wall_time_s"] = wall_time
    write_json(level_dir / "worker.json", record)
    return record


def score_record(record, reference_summary):
    accuracy = evaluate_accuracy(record, reference_summary)
    integration_ok = all(record["integration"]["gates"].values())
    score = max(
        float(accuracy[field]["decision_margin"]) / float(tolerance)
        for field, tolerance in TARGET_TOLERANCES.items()
    ) if integration_ok else None
    return accuracy, float(score) if score is not None else None


def record_score(record):
    score = record.get("score")
    return float(score) if score is not None else math.inf


def determine_stop(records, wall_time, *, max_levels=MAX_LEVELS,
                   wall_budget=WALL_BUDGET_S):
    successful = [record for record in records if record.get("status") == "passed"]
    if not successful:
        return None
    best = min(successful, key=record_score)
    if best["accuracy"]["all_targets_met"]:
        return "accuracy_met"
    if len(records) >= max_levels:
        return "level_budget_exhausted"
    if wall_time >= wall_budget:
        return "wall_budget_exhausted"

    best_so_far = math.inf
    improvements = []
    for record in successful:
        score = record_score(record)
        if not math.isfinite(score):
            improvements.append(None)
            continue
        if math.isfinite(best_so_far) and best_so_far > 0:
            improvements.append(float((best_so_far - score) / best_so_far))
        else:
            improvements.append(None)
        best_so_far = min(best_so_far, score)
    if len(successful) >= STAGNATION_RETRIES + 1:
        recent = improvements[-STAGNATION_RETRIES:]
        if all(value is not None and value < STAGNATION_TOLERANCE for value in recent):
            return "stagnation"
    return None


def run_case(case, reference_report, reference_path, output, executable):
    case_dir = output / case
    case_dir.mkdir()
    source_step = reference_path.parent / case / "geometry.step"
    expected_hash = reference_report["cases"][case]["step_sha256"]
    require(digest(source_step) == expected_hash, f"WP1 STEP hash mismatch for {case}")
    step = case_dir / "geometry.step"
    step.write_bytes(source_step.read_bytes())
    reference_summary = reference_report["cases"][case]["summary"]

    records = []
    size_field = None
    cumulative_wall = 0.0
    stop_reason = None
    for index in range(MAX_LEVELS):
        if records and cumulative_wall >= WALL_BUDGET_S:
            stop_reason = "wall_budget_exhausted"
            break
        level = f"L{index}"
        record = run_round(case, level, case_dir, step, executable, size_field)
        records.append(record)
        if record.get("status") != "passed":
            stop_reason = (
                "mesh_budget_exceeded"
                if f"above {MAX_TETRAHEDRA}" in record.get("error", "")
                else "round_failed"
            )
            break
        cumulative_wall += float(record["cost"]["subprocess_wall_time_s"])
        accuracy, score = score_record(record, reference_summary)
        record["accuracy"] = accuracy
        record["score"] = score
        stop_reason = determine_stop(records, cumulative_wall)
        if stop_reason is not None:
            break
        size_field = case_dir / level / "next-size-field.json"
        require(size_field.is_file(), f"Missing next size field for {case}/{level}")

    valid = [
        record for record in records
        if record.get("status") == "passed" and record.get("score") is not None
    ]
    best = min(valid, key=record_score) if valid else None
    report = {
        "execution_status": "passed" if all(
            record.get("status") == "passed" for record in records
        ) else "failed",
        "accuracy_status": "passed" if best and best["accuracy"]["all_targets_met"] else "not_passed",
        "case": case,
        "step_sha256": digest(step),
        "stop_reason": stop_reason,
        "best_level": best["level"] if best else None,
        "best_score": float(best["score"]) if best else None,
        "cumulative_wall_time_s": float(cumulative_wall),
        "run_count": len(records),
        "records": records,
    }
    write_json(case_dir / "report.json", report)
    return report


def run(output, reference_path, ccx=None):
    output = Path(output)
    output.mkdir(parents=True)
    reference_path = Path(reference_path)
    reference_report = json.loads(reference_path.read_text(encoding="utf-8"))
    require(reference_report.get("status") == "passed", "WP1 reference report is not passing")
    protocol_path = Path(__file__).resolve().parents[2] / "docs" / "PHASE11_WP3_PROTOCOL.md"
    executable = find_ccx(ccx)
    report = {
        "status": "failed",
        "phase": 11,
        "work_package": "WP3 adaptive remeshing loop",
        "protocol_version": PROTOCOL_VERSION,
        "protocol_sha256": digest(protocol_path) if protocol_path.is_file() else None,
        "reference_report_sha256": digest(reference_path),
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "gmsh": gmsh.__version__, "meshio": meshio.__version__,
            "numpy": np.__version__, "calculix": executable,
        },
        "spec": {
            "cases": CASES, "initial_size_mm": INITIAL_SIZE_MM,
            "max_levels": MAX_LEVELS, "max_tetrahedra": MAX_TETRAHEDRA,
            "wall_budget_s": WALL_BUDGET_S, "solver_timeout_s": SOLVER_TIMEOUT_S,
            "h_min_mm": H_MIN_MM, "h_max_mm": H_MAX_MM,
            "indicator_quantile": INDICATOR_QUANTILE,
            "size_exponent": SIZE_EXPONENT,
            "stagnation_retries": STAGNATION_RETRIES,
            "stagnation_tolerance": STAGNATION_TOLERANCE,
            "target_tolerances": TARGET_TOLERANCES,
        },
        "cases": {},
    }
    try:
        for case in CASES:
            report["cases"][case] = run_case(
                case, reference_report, reference_path, output, executable,
            )
        require(all(case["run_count"] >= 2 for case in report["cases"].values()),
                "Each case must execute an initial mesh and at least one adaptive remesh")
        report["status"] = "passed" if all(
            case["execution_status"] == "passed" for case in report["cases"].values()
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
    parser.add_argument("--timeout", type=int, default=SOLVER_TIMEOUT_S)
    parser.add_argument("--step", type=Path)
    parser.add_argument("--mesh", type=Path)
    parser.add_argument("--workdir", type=Path)
    parser.add_argument("--radius", type=float)
    parser.add_argument("--size", type=float)
    parser.add_argument("--level")
    parser.add_argument("--size-field", type=Path)
    args = parser.parse_args()
    try:
        if args.worker:
            require(all(value is not None for value in (
                args.step, args.mesh, args.workdir, args.radius, args.size, args.level,
            )), "Worker mode requires step, mesh, workdir, radius, size and level")
            run_worker(args)
            return
        require(args.output is not None, "--output is required")
        report = run(args.output, args.reference, args.ccx)
        require(report["status"] == "passed", "Phase 11 WP3 adaptive report failed")
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 11 WP3 adaptive check completed: {args.output}")


if __name__ == "__main__":
    main()
