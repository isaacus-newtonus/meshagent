"""Phase 11 WP4 combined indicators and repeated cost experiments."""

import argparse
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

import gmsh
import meshio
import numpy as np
from scipy.stats import t as student_t

from ..geometry3d import analyze_step
from .calculix import find_ccx, parse_dat, solve_static
from .phase11_adaptive import (
    H_MAX_MM, H_MIN_MM, INITIAL_SIZE_MM, MAX_LEVELS, MAX_TETRAHEDRA,
    SOLVER_TIMEOUT_S, WALL_BUDGET_S, determine_stop, generate_adaptive_mesh,
    load_size_field, size_field_from_indicator, write_size_field,
)
from .phase11_baseline import generate_uniform_mesh, level_name
from .phase11_indicator import (
    combined_stress_residual_indicator, element_stress_tensor,
)
from .phase11_reference import (
    TARGET_TOLERANCES, digest, integration_diagnostics, require, write_json,
    write_sha256sums,
)
from .static_milestone import generate_mesh as generate_single_geometric_mesh
from .static_milestone import verified_mesh
from .symmetric_static import (
    REGIONS, SymmetricPlateTemplate, bind_template, create_step,
    generate_semantic_mesh, solve_calculix, verify_mesh, world_mesh_to_local,
)

PROTOCOL_VERSION = "1.1"
SINGLE_CASES = ("plate-r4", "plate-r6")
SYMMETRIC_CASE = "symmetric-r4"
REPEATS = 3
BASELINE_SIZES_MM = (1.8, 1.25, 0.85, 0.75)
WP4_H_MAX_MM = float(os.environ["PHASE11_WP4_H_MAX_MM"]) if "PHASE11_WP4_H_MAX_MM" in os.environ else None


def effective_h_max(case):
    """Size-field cap: env override, else adopted rule clip(5/r, 1.0, 1.25).

    Adopted for single-hole plates by the pre-registered cap validation v2
    (PHASE11_CAP_V2_REPORT); symmetric topology keeps the WP4 cap of 1.0
    (its adaptive cost verdict was negative at both tested caps).
    """
    if WP4_H_MAX_MM is not None:
        return WP4_H_MAX_MM
    if is_symmetric(case):
        return 1.0
    return min(1.25, max(1.0, 5.0 / case_radius(case)))
SYMMETRIC_TOLERANCES = {
    "end_mean_ux_mm": 0.01,
    "left_annulus_sigma_xx_mpa": 0.02,
    "right_annulus_sigma_xx_mpa": 0.02,
}


def is_symmetric(case):
    return case == SYMMETRIC_CASE


def case_radius(case):
    if is_symmetric(case):
        return 4.0
    require(case.startswith("plate-r"), f"Unknown single-hole case: {case}")
    return float(case[len("plate-r"):] )


def case_tolerances(case):
    return SYMMETRIC_TOLERANCES if is_symmetric(case) else TARGET_TOLERANCES


def prepare_case(case, output, reference_path):
    case_dir = output / case
    case_dir.mkdir()
    if not is_symmetric(case):
        source = reference_path.parent / case / "geometry.step"
        step = case_dir / "geometry.step"
        step.write_bytes(source.read_bytes())
        return case_dir, step, None, None
    template = SymmetricPlateTemplate(4.0)
    step = create_step(case_dir / "geometry.step", template)
    analysis = analyze_step(step)
    cad_binding = bind_template(analysis, template)
    write_json(case_dir / "design.json", template.to_dict())
    write_json(case_dir / "cad-binding.json", cad_binding)
    return case_dir, step, template, cad_binding


def generate_symmetric_uniform_mesh(step, world_mesh_path, cad_binding, size):
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.RandomSeed", 1)
        solid, _ = load_step_for_wp4(step)
        groups = {
            name: list(cad_binding["regions"][name]["selected_tags"])
            for name in REGIONS
        }
        gmsh.model.addPhysicalGroup(3, [solid], name="solid")
        for name, tags in groups.items():
            gmsh.model.addPhysicalGroup(2, tags, name=name)
        options = {
            "General.NumThreads": 1, "Mesh.Algorithm3D": 1, "Mesh.ElementOrder": 1,
            "Mesh.RecombineAll": 0, "Mesh.MeshSizeMin": size, "Mesh.MeshSizeMax": size,
            "Mesh.MeshSizeFromPoints": 0, "Mesh.MeshSizeFromCurvature": 0,
            "Mesh.MeshSizeExtendFromBoundary": 0, "Mesh.Optimize": 1,
            "Mesh.MshFileVersion": 4.1, "Mesh.Binary": 1,
        }
        for option, value in options.items():
            gmsh.option.setNumber(option, value)
        gmsh.model.mesh.generate(3)
        gmsh.write(str(world_mesh_path))
    finally:
        gmsh.finalize()


def load_step_for_wp4(step):
    from .static_milestone import load_step
    return load_step(step)


def generate_symmetric_adaptive_mesh(step, world_mesh_path, cad_binding, size_field_path):
    centers, sizes = load_size_field(size_field_path)
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.RandomSeed", 1)
        solid, _ = load_step_for_wp4(step)
        groups = {
            name: list(cad_binding["regions"][name]["selected_tags"])
            for name in REGIONS
        }
        gmsh.model.addPhysicalGroup(3, [solid], name="solid")
        for name, tags in groups.items():
            gmsh.model.addPhysicalGroup(2, tags, name=name)
        options = {
            "General.NumThreads": 1, "Mesh.Algorithm3D": 1, "Mesh.ElementOrder": 1,
            "Mesh.RecombineAll": 0, "Mesh.MeshSizeMin": H_MIN_MM,
            "Mesh.MeshSizeMax": H_MAX_MM, "Mesh.MeshSizeFromPoints": 0,
            "Mesh.MeshSizeFromCurvature": 0, "Mesh.MeshSizeExtendFromBoundary": 0,
            "Mesh.Optimize": 1, "Mesh.MshFileVersion": 4.1,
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
            bore_surfaces = [
                tag for name in ("bore_left", "bore_right")
                for tag in groups[name]
            ]
            distance = gmsh.model.mesh.field.add("Distance")
            gmsh.model.mesh.field.setNumbers(distance, "SurfacesList", bore_surfaces)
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
            gmsh.write(str(world_mesh_path))
        finally:
            gmsh.view.remove(view)
    finally:
        gmsh.finalize()


def generate_case_mesh(case, strategy, step, mesh_path, template, cad_binding,
                       size, size_field=None):
    mesh_path.parent.mkdir(parents=True, exist_ok=True)
    if not is_symmetric(case):
        if strategy == "geometric":
            generate_single_geometric_mesh(step, mesh_path, case_radius(case), size)
        elif strategy == "uniform":
            generate_uniform_mesh(step, mesh_path, case_radius(case), size)
        else:
            require(size_field is not None, "Adaptive meshing requires a size field")
            generate_adaptive_mesh(step, mesh_path, case_radius(case), size, size_field)
        return
    world_mesh = mesh_path.with_name("mesh-world.msh")
    if strategy == "geometric":
        generate_semantic_mesh(step, world_mesh, cad_binding, size, regions=REGIONS)
    elif strategy == "uniform":
        generate_symmetric_uniform_mesh(step, world_mesh, cad_binding, size)
    else:
        require(size_field is not None, "Adaptive meshing requires a size field")
        generate_symmetric_adaptive_mesh(step, world_mesh, cad_binding, size_field)
    world_mesh_to_local(world_mesh, mesh_path, template.frame)


def verify_case_mesh(case, mesh_path, template):
    if is_symmetric(case):
        return verify_mesh(mesh_path, template)
    return verified_mesh(mesh_path, case_radius(case))


def extract_case_targets(case, mesh_path, workdir, solver_result, template):
    data = meshio.gmsh.read(mesh_path)
    tables = parse_dat(workdir / "job.dat")
    tetrahedra = data.cells_dict["tetra"]
    stress = element_stress_tensor(tables["stresses"], tetrahedra)
    targets = {"end_mean_ux_mm": float(solver_result["end_mean_ux_mm"])}
    diagnostics = {}
    if is_symmetric(case):
        for side, center in zip(("left", "right"), template.hole_centers):
            diagnostic = integration_diagnostics(
                data, tables["stresses"], template.radius_mm, center=center,
            )
            diagnostics[side] = diagnostic
            targets[f"{side}_annulus_sigma_xx_mpa"] = diagnostic["stress_n12_mpa"]
    else:
        diagnostic = integration_diagnostics(data, tables["stresses"], case_radius(case))
        diagnostics["annulus"] = diagnostic
        targets["annulus_mean_sigma_xx_mpa"] = diagnostic["stress_n12_mpa"]
    return data, tetrahedra, stress, targets, diagnostics


def run_worker(args):
    from .phase11_reference import process_peak_rss_mb

    case_dir = Path(args.case_dir)
    step = Path(args.step)
    mesh_path = Path(args.mesh)
    workdir = Path(args.workdir)
    template = None
    cad_binding = None
    if is_symmetric(args.case):
        template = SymmetricPlateTemplate(**json.loads(
            (case_dir / "design.json").read_text(encoding="utf-8")
        ))
        cad_binding = json.loads((case_dir / "cad-binding.json").read_text(encoding="utf-8"))
    cpu_started = time.process_time()
    wall_started = time.perf_counter()
    mesh_started = time.perf_counter()
    if is_symmetric(args.case):
        generate_case_mesh(
            args.case, args.strategy, step, mesh_path, template, cad_binding,
            args.size, args.size_field,
        )
    else:
        gmsh.initialize([], readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("Mesh.RandomSeed", 1)
            generate_case_mesh(
                args.case, args.strategy, step, mesh_path, template, cad_binding,
                args.size, args.size_field,
            )
        finally:
            gmsh.finalize()
    mesh_time = time.perf_counter() - mesh_started
    mesh, binding, audit = verify_case_mesh(args.case, mesh_path, template)
    tetrahedra_count = int(audit["metrics"]["tetrahedra"])
    require(tetrahedra_count <= MAX_TETRAHEDRA,
            f"Reference mesh has {tetrahedra_count} tetrahedra, above {MAX_TETRAHEDRA}")
    del mesh, binding
    solve_started = time.perf_counter()
    executable = find_ccx(args.ccx)
    if is_symmetric(args.case):
        solver_result, _ = solve_calculix(
            mesh_path, template, workdir, executable, args.timeout,
        )
    else:
        solver_result, _, _ = solve_static(
            mesh_path, case_radius(args.case), workdir, executable, args.timeout,
        )
    solve_time = time.perf_counter() - solve_started
    data, tetrahedra, stress, targets, diagnostics = extract_case_targets(
        args.case, mesh_path, workdir, solver_result, template,
    )
    vertices = data.points[tetrahedra]
    determinant = np.linalg.det(
        (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1),
    )
    indicator_summary = None
    field_summary = None
    field_path = None
    if args.need_indicator:
        indicator, indicator_summary = combined_stress_residual_indicator(
            data.points, tetrahedra, determinant, stress,
        )
        centers, sizes, field_summary = size_field_from_indicator(
            data.points, tetrahedra, indicator, h_max=effective_h_max(args.case),
        )
        field_path = workdir.parent / "next-size-field.json"
        write_size_field(field_path, centers, sizes)
    cost = {
        "mesh_wall_time_s": float(mesh_time),
        "solve_wall_time_s": float(solve_time),
        "total_wall_time_s": float(time.perf_counter() - wall_started),
        "cpu_time_s": float(time.process_time() - cpu_started),
        "process_peak_rss_mb": process_peak_rss_mb(),
        "mesh_file_bytes": int(mesh_path.stat().st_size),
    }
    record = {
        "case": args.case, "strategy": args.strategy, "level": args.level,
        "repeat": int(args.repeat), "used_size_field": bool(args.size_field),
        "effective_h_max_mm": effective_h_max(args.case),
        "mesh_sha256": digest(mesh_path), "tetrahedra": tetrahedra_count,
        "dofs": int(solver_result["dofs"]), "targets": targets,
        "integration": diagnostics, "indicator": indicator_summary,
        "next_size_field": (
            {"file": field_path.name, **field_summary} if field_path is not None else None
        ),
        "cost": cost,
    }
    write_json(workdir / "result.json", {
        "audit": audit, "solver_result": solver_result, "targets": targets,
        "integration": diagnostics, "indicator": indicator_summary,
        "next_size_field": record["next_size_field"], "cost": cost,
    })
    print(json.dumps(record, allow_nan=False))


def run_level(case, strategy, level, repeat, case_dir, run_dir, step, template,
              cad_binding, executable, size, timeout, size_field=None,
              need_indicator=False):
    level_dir = run_dir / level
    level_dir.mkdir(parents=True)
    mesh_path = level_dir / "mesh.msh"
    workdir = level_dir / "solver"
    command = [
        sys.executable, "-m", "mesh_agent.physics.phase11_wp4", "--worker",
        "--case", case, "--case-dir", str(case_dir), "--step", str(step),
        "--mesh", str(mesh_path), "--workdir", str(workdir),
        "--strategy", strategy, "--level", level, "--repeat", str(repeat),
        "--size", str(size), "--timeout", str(timeout),
    ]
    if size_field is not None:
        command.extend(["--size-field", str(size_field)])
    if need_indicator:
        command.append("--need-indicator")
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
            "level": level, "repeat": int(repeat),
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
            "level": level, "repeat": int(repeat),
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
            "level": level, "repeat": int(repeat),
            "error": f"Worker returned invalid JSON: {error}",
            "subprocess_wall_time_s": wall_time,
        }
        write_json(level_dir / "failure.json", failure)
        return failure
    record["status"] = "passed"
    record["cost"]["subprocess_wall_time_s"] = wall_time
    write_json(level_dir / "worker.json", record)
    return record


def evaluate_accuracy(case, record, reference_summary):
    accuracy = {}
    for field, tolerance in case_tolerances(case).items():
        reference = reference_summary[field]
        value = float(record["targets"][field])
        expected = float(reference["reference_value"])
        require(math.isfinite(value) and math.isfinite(expected) and expected != 0,
                f"Invalid target value for {case}/{field}")
        error = abs(value - expected) / abs(expected)
        if field == "end_mean_ux_mm":
            integration_uncertainty = 0.0
            integration_ok = True
        else:
            key = "annulus" if not is_symmetric(case) else field.split("_", 1)[0]
            diagnostic = record["integration"][key]
            integration_uncertainty = float(diagnostic["stress_refinement_delta"])
            integration_ok = all(diagnostic["gates"].values())
        margin = error + float(reference["reference_uncertainty"]) + integration_uncertainty
        accuracy[field] = {
            "relative_error": float(error),
            "reference_uncertainty": float(reference["reference_uncertainty"]),
            "integration_uncertainty": integration_uncertainty,
            "integration_gates_passed": bool(integration_ok),
            "decision_margin": float(margin),
            "tolerance": float(tolerance),
            "accuracy_met": bool(margin <= tolerance and integration_ok),
        }
    accuracy["all_targets_met"] = all(
        accuracy[field]["accuracy_met"] for field in case_tolerances(case)
    )
    return accuracy


def score_record(case, record, reference_summary):
    accuracy = evaluate_accuracy(case, record, reference_summary)
    integration_ok = all(
        accuracy[field]["integration_gates_passed"] for field in case_tolerances(case)
    )
    score = max(
        float(accuracy[field]["decision_margin"]) / float(tolerance)
        for field, tolerance in case_tolerances(case).items()
    ) if integration_ok else None
    return accuracy, float(score) if score is not None else None


def summarize_reference_records(records, tolerances):
    require(len(records) == 3, "Reference summary requires three levels")
    summary = {}
    for field, tolerance in tolerances.items():
        values = [float(record["targets"][field]) for record in records]
        reference = values[-1]
        delta_1 = abs(values[1] - values[0]) / abs(reference)
        delta_2 = abs(values[2] - values[1]) / abs(reference)
        uncertainty = max(delta_1, delta_2)
        require(uncertainty <= tolerance,
                f"Reference uncertainty for {field} is {uncertainty:.3%}, above {tolerance:.3%}")
        summary[field] = {
            "reference_value": reference,
            "delta_fine_to_finer": float(delta_1),
            "delta_finer_to_finest": float(delta_2),
            "reference_uncertainty": float(uncertainty),
            "tolerance": float(tolerance),
        }
    return summary


def run_baseline(case, repeat, case_dir, step, template, cad_binding,
                 reference_summary, executable, timeout):
    run_dir = case_dir / f"repeat-{repeat}" / "geometric"
    records = []
    first_passing = None
    cumulative_wall = 0.0
    for size in BASELINE_SIZES_MM:
        level = level_name(size)
        record = run_level(
            case, "geometric", level, repeat, case_dir, run_dir, step,
            template, cad_binding, executable, size, timeout,
        )
        records.append(record)
        if record.get("status") != "passed":
            break
        cumulative_wall += float(record["cost"]["subprocess_wall_time_s"])
        accuracy, score = score_record(case, record, reference_summary)
        record["accuracy"] = accuracy
        record["score"] = score
        if accuracy["all_targets_met"]:
            first_passing = record
            break
    report = {
        "execution_status": "passed" if all(
            record.get("status") == "passed" for record in records
        ) else "failed",
        "accuracy_status": "passed" if first_passing is not None else "not_passed",
        "case": case, "strategy": "geometric", "repeat": int(repeat),
        "first_passing_level": first_passing["level"] if first_passing else None,
        "cost_to_pass_s": (
            float(cumulative_wall) if first_passing else None
        ),
        "cumulative_wall_time_s": float(cumulative_wall),
        "records": records,
    }
    write_json(run_dir / "report.json", report)
    return report


def run_adaptive(case, repeat, case_dir, step, template, cad_binding,
                 reference_summary, executable, timeout):
    run_dir = case_dir / f"repeat-{repeat}" / "adaptive-combined"
    records = []
    size_field = None
    cumulative_wall = 0.0
    stop_reason = None
    for index in range(MAX_LEVELS):
        if records and cumulative_wall >= WALL_BUDGET_S:
            stop_reason = "wall_budget_exhausted"
            break
        level = f"L{index}"
        strategy = "geometric" if index == 0 else "adaptive"
        record = run_level(
            case, strategy, level, repeat, case_dir, run_dir, step,
            template, cad_binding, executable, INITIAL_SIZE_MM, timeout,
            size_field=size_field, need_indicator=True,
        )
        records.append(record)
        if record.get("status") != "passed":
            stop_reason = (
                "mesh_budget_exceeded"
                if f"above {MAX_TETRAHEDRA}" in record.get("error", "")
                else "round_failed"
            )
            break
        cumulative_wall += float(record["cost"]["subprocess_wall_time_s"])
        accuracy, score = score_record(case, record, reference_summary)
        record["accuracy"] = accuracy
        record["score"] = score
        stop_reason = determine_stop(records, cumulative_wall)
        if stop_reason is not None:
            break
        size_field = run_dir / level / "next-size-field.json"
        require(size_field.is_file(), f"Missing next size field for {case}/{level}")

    valid = [
        record for record in records
        if record.get("status") == "passed" and record.get("score") is not None
    ]
    best = min(valid, key=lambda record: record["score"]) if valid else None
    accuracy_status = "passed" if best and best["accuracy"]["all_targets_met"] else "not_passed"
    report = {
        "execution_status": "passed" if all(
            record.get("status") == "passed" for record in records
        ) else "failed",
        "accuracy_status": accuracy_status,
        "case": case, "strategy": "adaptive-combined", "repeat": int(repeat),
        "stop_reason": stop_reason,
        "best_level": best["level"] if best else None,
        "best_score": float(best["score"]) if best else None,
        "cost_to_pass_s": float(cumulative_wall) if accuracy_status == "passed" else None,
        "cumulative_wall_time_s": float(cumulative_wall),
        "records": records,
    }
    write_json(run_dir / "report.json", report)
    return report


def build_symmetric_reference(case_dir, step, template, cad_binding, executable, timeout):
    run_dir = case_dir / "reference"
    records = []
    for size in (1.25, 0.85, 0.75):
        level = f"ref-{level_name(size)}"
        record = run_level(
            SYMMETRIC_CASE, "geometric", level, 0, case_dir, run_dir, step,
            template, cad_binding, executable, size, timeout,
        )
        require(record.get("status") == "passed",
                f"Symmetric reference failed at {size} mm: {record.get('error')}")
        records.append(record)
    summary = summarize_reference_records(records, SYMMETRIC_TOLERANCES)
    report = {"status": "passed", "records": records, "summary": summary}
    write_json(run_dir / "report.json", report)
    return summary


def cost_statistics(values):
    finite = [float(value) for value in values if value is not None and math.isfinite(value)]
    if not finite:
        return {"count": 0, "mean": None, "std": None, "min": None, "max": None}
    array = np.asarray(finite)
    return {
        "count": len(finite),
        "mean": float(array.mean()),
        "std": float(array.std(ddof=1)) if len(finite) > 1 else 0.0,
        "min": float(array.min()),
        "max": float(array.max()),
    }


def paired_statistics(pairs):
    differences = np.asarray([
        float(adaptive - geometric)
        for geometric, adaptive in pairs
        if geometric is not None and adaptive is not None
    ], dtype=float)
    if len(differences) == 0:
        return {"count": 0, "mean": None, "std": None, "ci95": None}
    mean = float(differences.mean())
    std = float(differences.std(ddof=1)) if len(differences) > 1 else 0.0
    half_width = (
        float(student_t.ppf(0.975, len(differences) - 1)) * std / math.sqrt(len(differences))
        if len(differences) > 1 else None
    )
    return {
        "count": len(differences), "mean": mean, "std": std,
        "ci95": [mean - half_width, mean + half_width] if half_width is not None else None,
    }


def summarize_repeats(runs):
    geometric_costs = [run["geometric"]["cost_to_pass_s"] for run in runs]
    adaptive_costs = [run["adaptive-combined"]["cost_to_pass_s"] for run in runs]
    pairs = list(zip(geometric_costs, adaptive_costs))
    return {
        "geometric_cost_s": cost_statistics(geometric_costs),
        "adaptive_combined_cost_s": cost_statistics(adaptive_costs),
        "paired_adaptive_minus_geometric_s": paired_statistics(pairs),
        "geometric_successes": sum(
            run["geometric"]["accuracy_status"] == "passed" for run in runs
        ),
        "adaptive_successes": sum(
            run["adaptive-combined"]["accuracy_status"] == "passed" for run in runs
        ),
    }


def run(output, reference_path, ccx=None, timeout=SOLVER_TIMEOUT_S):
    output = Path(output)
    output.mkdir(parents=True)
    reference_path = Path(reference_path)
    reference_report = json.loads(reference_path.read_text(encoding="utf-8"))
    require(reference_report.get("status") == "passed", "WP1 reference report is not passing")
    protocol_path = Path(__file__).resolve().parents[2] / "docs" / "PHASE11_WP4_PROTOCOL.md"
    executable = find_ccx(ccx)
    report = {
        "status": "failed",
        "phase": 11,
        "work_package": "WP4 combined indicator and repeated costs",
        "protocol_version": PROTOCOL_VERSION,
        "protocol_sha256": digest(protocol_path) if protocol_path.is_file() else None,
        "reference_report_sha256": digest(reference_path),
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "gmsh": gmsh.__version__, "meshio": meshio.__version__,
            "numpy": np.__version__, "calculix": executable,
        },
        "spec": {
            "single_cases": SINGLE_CASES, "symmetric_case": SYMMETRIC_CASE,
            "repeats": REPEATS, "baseline_sizes_mm": BASELINE_SIZES_MM,
            "initial_size_mm": INITIAL_SIZE_MM, "max_levels": MAX_LEVELS,
            "max_tetrahedra": MAX_TETRAHEDRA, "wall_budget_s": WALL_BUDGET_S,
            "solver_timeout_s": timeout, "h_min_mm": H_MIN_MM, "h_max_mm": H_MAX_MM,
            "size_field_h_max_mm": WP4_H_MAX_MM,
            "size_field_h_max_rule": "env PHASE11_WP4_H_MAX_MM if set else clip(5/radius,1.0,1.25) single-hole, 1.0 symmetric",
            "single_target_tolerances": TARGET_TOLERANCES,
            "symmetric_target_tolerances": SYMMETRIC_TOLERANCES,
            "indicator": "normalized stress recovery plus interior traction-jump residual",
        },
        "cases": {},
    }
    try:
        for case in SINGLE_CASES:
            case_dir, step, template, cad_binding = prepare_case(
                case, output, reference_path,
            )
            reference_summary = reference_report["cases"][case]["summary"]
            runs = []
            for repeat in range(1, REPEATS + 1):
                geometric = run_baseline(
                    case, repeat, case_dir, step, template, cad_binding,
                    reference_summary, executable, timeout,
                )
                adaptive = run_adaptive(
                    case, repeat, case_dir, step, template, cad_binding,
                    reference_summary, executable, timeout,
                )
                runs.append({"repeat": repeat, "geometric": geometric,
                             "adaptive-combined": adaptive})
            case_report = {
                "status": "passed" if all(
                    run["geometric"]["execution_status"] == "passed"
                    and run["adaptive-combined"]["execution_status"] == "passed"
                    for run in runs
                ) else "failed",
                "case": case, "reference": reference_summary,
                "runs": runs, "statistics": summarize_repeats(runs),
                "strategy_run_count": len(runs) * 2,
            }
            write_json(case_dir / "report.json", case_report)
            report["cases"][case] = case_report

        case_dir, step, template, cad_binding = prepare_case(
            SYMMETRIC_CASE, output, reference_path,
        )
        reference_summary = build_symmetric_reference(
            case_dir, step, template, cad_binding, executable, timeout,
        )
        adaptive = run_adaptive(
            SYMMETRIC_CASE, 1, case_dir, step, template, cad_binding,
            reference_summary, executable, timeout,
        )
        symmetric_report = {
            "status": "passed" if adaptive["execution_status"] == "passed" else "failed",
            "case": SYMMETRIC_CASE, "reference": reference_summary,
            "adaptive-combined": adaptive, "strategy_run_count": 1,
        }
        write_json(case_dir / "report.json", symmetric_report)
        report["cases"][SYMMETRIC_CASE] = symmetric_report
        report["repeated_strategy_run_count"] = sum(
            case["strategy_run_count"] for case in report["cases"].values()
            if case["case"] in SINGLE_CASES
        )
        require(report["repeated_strategy_run_count"] == 12,
                "Expected 12 repeated strategy runs")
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
    parser.add_argument("--timeout", type=int, default=SOLVER_TIMEOUT_S)
    parser.add_argument("--case")
    parser.add_argument("--case-dir", type=Path)
    parser.add_argument("--step", type=Path)
    parser.add_argument("--mesh", type=Path)
    parser.add_argument("--workdir", type=Path)
    parser.add_argument("--strategy", choices=("geometric", "uniform", "adaptive"))
    parser.add_argument("--level")
    parser.add_argument("--repeat", type=int, default=0)
    parser.add_argument("--size", type=float)
    parser.add_argument("--size-field", type=Path)
    parser.add_argument("--need-indicator", action="store_true")
    args = parser.parse_args()
    try:
        if args.worker:
            require(all(value is not None for value in (
                args.case, args.case_dir, args.step, args.mesh, args.workdir,
                args.strategy, args.level, args.size,
            )), "Worker mode is missing required arguments")
            run_worker(args)
            return
        require(args.output is not None, "--output is required")
        report = run(args.output, args.reference, args.ccx, args.timeout)
        require(report["status"] == "passed", "Phase 11 WP4 report failed")
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 11 WP4 experiment completed: {args.output}")


if __name__ == "__main__":
    main()
