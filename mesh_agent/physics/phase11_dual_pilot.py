"""Phase 11 dual-weighted residual pilot runner (bar machinery + plate-r4).

Each level runs in a subprocess worker (the Phase 11 WP2 pattern) so that
large refined-dual factorizations do not accumulate memory in one process.
"""

import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

import gmsh
import numpy as np
import skfem

from .phase11_dual import (
    BAR_FIXED_COMPONENTS,
    PLATE_FIXED_COMPONENTS,
    analytic_end_ux,
    bar_planes,
    dwr_indicators,
    element_stresses,
    plate_planes,
    refined_dual,
    solve_bar_dual,
    solve_plate_dual,
    spearman_correlation,
    true_energy_errors_analytic,
    true_energy_errors_reference,
)
from .phase11_indicator import (
    combined_stress_residual_indicator,
    stress_recovery_indicator,
)
from .static_milestone import (
    elastic_solve,
    export_step,
    generate_mesh,
    require,
    verified_mesh,
    write_json,
)

LEVELS_MM = (2.6, 1.8, 1.25)
REFERENCE_SIZE_MM = 0.75
WP1_REFERENCE_END_MEAN_MM = 0.0022245786372793275
RESIDUAL_GATE = 1e-8
REFERENCE_CROSSCHECK_GATE = 1e-6
EFFECTIVITY_BAND = (0.5, 2.0)
EFFECTIVITY_MIN_REL_TRUE_ERROR = 0.01


def _indicator_pack(mesh, basis, displacement, lam, mu):
    points = np.asarray(mesh.p)
    tetra = np.asarray(mesh.t)
    vertices = points.T[tetra.T]
    determinant = np.linalg.det((vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1))
    voigt, _ = element_stresses(basis, displacement, lam, mu)
    recovery, recovery_summary = stress_recovery_indicator(
        points.T, tetra.T, determinant, voigt
    )
    combined, combined_summary = combined_stress_residual_indicator(
        points.T, tetra.T, determinant, voigt
    )
    return {
        "wp3_recovery": (recovery, recovery_summary),
        "wp4_combined": (combined, combined_summary),
    }


def _level_record(mesh, solution, refined, true_energy, fixed_components):
    basis = solution["basis"]
    lam, mu = solution["lam"], solution["mu"]
    eta, total = dwr_indicators(
        mesh, basis, solution["displacement"], solution["dual_end"], refined,
        lam, mu, fixed_components,
    )
    indicators = _indicator_pack(mesh, basis, solution["displacement"], lam, mu)
    record = {
        "tetrahedra": int(np.asarray(mesh.t).shape[1]),
        "dofs": int(basis.N),
        "end_mean_ux_mm": solution["end_mean_ux_mm"],
        "primal_free_residual_rel": solution["primal_free_residual_rel"],
        "dual_free_residual_rel": solution["dual_free_residual_rel"],
        "dual_proportionality_rel": solution["dual_proportionality_rel"],
        "dwr_total_signed": total,
        "dwr_sum_abs": float(np.abs(eta).sum()),
        "true_energy_total": float(true_energy.sum()),
        "spearman_dwr": spearman_correlation(np.abs(eta), true_energy),
        "spearman_wp3": spearman_correlation(indicators["wp3_recovery"][0], true_energy),
        "spearman_wp4": spearman_correlation(indicators["wp4_combined"][0], true_energy),
        "wp3_global": indicators["wp3_recovery"][1]["global_indicator"],
        "wp4_global": indicators["wp4_combined"][1]["global_indicator"],
    }
    if "dual_mid_cosine_with_primal" in solution:
        record.update({
            "dual_mid_free_residual_rel": solution["dual_mid_free_residual_rel"],
            "dual_mid_cosine_with_primal": solution["dual_mid_cosine_with_primal"],
        })
    return record


def evaluate_gates(bar_levels, plate_levels):
    """Frozen protocol gates (configs/phase11_dual_pilot.json)."""
    residuals_ok = all(
        level["primal_free_residual_rel"] <= RESIDUAL_GATE
        and level["dual_free_residual_rel"] <= RESIDUAL_GATE
        for level in bar_levels + plate_levels
    )
    effectivity = {}
    effectivity_ok = True
    for level in plate_levels:
        if level["rel_true_error"] > EFFECTIVITY_MIN_REL_TRUE_ERROR:
            ratio = level["dwr_total_signed"] / level["true_j_error_signed"]
            effectivity[level["level"]] = {
                "ratio": ratio,
                "in_band": EFFECTIVITY_BAND[0] <= ratio <= EFFECTIVITY_BAND[1],
            }
            effectivity_ok &= effectivity[level["level"]]["in_band"]
    spearman_ok = all(
        level["spearman_dwr"] >= level["spearman_wp4"] for level in plate_levels
    )
    crosscheck = plate_levels[0].get("reference_crosscheck_rel") if plate_levels else None
    return {
        "residuals_pass": bool(residuals_ok),
        "reference_crosscheck_pass": bool(
            crosscheck is not None and crosscheck <= REFERENCE_CROSSCHECK_GATE
        ),
        "effectivity": effectivity,
        "effectivity_pass": bool(effectivity_ok and effectivity),
        "spearman_not_below_wp4_pass": bool(spearman_ok),
        "passed": bool(
            residuals_ok
            and crosscheck is not None
            and crosscheck <= REFERENCE_CROSSCHECK_GATE
            and effectivity_ok
            and effectivity
            and spearman_ok
        ),
    }


def _gmsh_session():
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("Mesh.RandomSeed", 1)


def run_worker(case, size, step_path, mesh_path, record_path, reference_mesh_path=None,
               reference_mode=False):
    """One level in-process (invoked as a subprocess by the parent runner)."""
    radius = 0.0 if case == "bar" else 4.0
    _gmsh_session()
    try:
        started = time.monotonic()
        if not Path(step_path).is_file():
            export_step(Path(step_path), radius)
        generate_mesh(Path(step_path), Path(mesh_path), radius, size)
        mesh, binding, audit = verified_mesh(Path(mesh_path), radius)
        mesh_time = time.monotonic() - started
        started = time.monotonic()
        elastic = elastic_solve(mesh, binding, radius)
        if radius:
            planes = plate_planes(mesh)
            solution = solve_plate_dual(mesh, planes)
            fixed_components = PLATE_FIXED_COMPONENTS
        else:
            planes = bar_planes(mesh)
            solution = solve_bar_dual(mesh, planes)
            fixed_components = BAR_FIXED_COMPONENTS
        require(
            abs(solution["end_mean_ux_mm"] - elastic["end_mean_ux_mm"]) <= 1e-12,
            "Dual-module assembly disagrees with elastic_solve",
        )
        record = {
            "level": f"h{size:g}",
            "size_mm": size,
            "tetrahedra_audit": audit["metrics"]["tetrahedra"],
            "elastic_end_mean_ux_mm": elastic["end_mean_ux_mm"],
            "mesh_wall_time_s": mesh_time,
        }
        if reference_mode:
            record.update({
                "end_mean_ux_mm": solution["end_mean_ux_mm"],
                "tetrahedra": int(np.asarray(mesh.t).shape[1]),
                "dofs": int(solution["basis"].N),
            })
            write_json(Path(record_path), record)
            return record
        refined = refined_dual(mesh, planes, fixed_components)
        if radius:
            ref_mesh, _, _ = verified_mesh(Path(reference_mesh_path), radius)
            ref_solution = solve_plate_dual(ref_mesh, plate_planes(ref_mesh))
            reference = (ref_mesh, ref_solution["basis"], ref_solution["displacement"])
            j_reference = ref_solution["end_mean_ux_mm"]
            true_energy = true_energy_errors_reference(
                mesh, solution["basis"], solution["displacement"], reference,
                solution["lam"], solution["mu"],
            )
            record.update({
                "reference_end_mean_ux_mm": j_reference,
                "reference_crosscheck_rel": abs(
                    j_reference - WP1_REFERENCE_END_MEAN_MM
                ) / WP1_REFERENCE_END_MEAN_MM,
                "true_j_error_signed": j_reference - solution["end_mean_ux_mm"],
                "rel_true_error": abs(j_reference - solution["end_mean_ux_mm"]) / j_reference,
            })
        else:
            true_energy = true_energy_errors_analytic(
                mesh, solution["basis"], solution["displacement"],
                solution["lam"], solution["mu"],
            )
            exact = analytic_end_ux()
            record.update({
                "analytic_end_ux_mm": exact,
                "rel_true_error": abs(exact - solution["end_mean_ux_mm"]) / exact,
            })
        record.update(_level_record(mesh, solution, refined, true_energy, fixed_components))
        record["solve_wall_time_s"] = time.monotonic() - started
        write_json(Path(record_path), record)
        return record
    finally:
        gmsh.finalize()


def _run_worker_subprocess(case, size, step, mesh_path, record_path,
                           reference_mesh_path=None, reference_mode=False):
    command = [
        sys.executable, "-m", "mesh_agent.physics.phase11_dual_pilot",
        "--worker", "--worker-case", case, "--worker-size", str(size),
        "--worker-step", str(step), "--worker-mesh", str(mesh_path),
        "--worker-record", str(record_path),
    ]
    if reference_mode:
        command += ["--worker-reference"]
    if reference_mesh_path is not None:
        command += ["--worker-reference-mesh", str(reference_mesh_path)]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"Worker failed for {case} h{size:g}:\n{result.stdout}\n{result.stderr}"
        )
    return json.loads(Path(record_path).read_text(encoding="utf-8"))


def run(output):
    output = Path(output)
    require(not output.exists(), "Output directory must not exist")
    output.mkdir(parents=True)
    report = {
        "status": "failed",
        "protocol": "configs/phase11_dual_pilot.json",
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gmsh": gmsh.__version__,
            "scikit_fem": skfem.__version__,
            "numpy": np.__version__,
        },
        "bar_levels": [],
        "plate_levels": [],
    }
    try:
        bar_dir = output / "bar"
        bar_dir.mkdir()
        bar_step = bar_dir / "geometry.step"
        for size in LEVELS_MM:
            record = _run_worker_subprocess(
                "bar", size, bar_step, bar_dir / f"h{size:g}.msh", bar_dir / f"h{size:g}.json"
            )
            report["bar_levels"].append(record)
            print(f"bar h{size:g} done: {record['level']}", flush=True)

        plate_dir = output / "plate-r4"
        plate_dir.mkdir()
        plate_step = plate_dir / "geometry.step"
        reference_mesh = plate_dir / "reference-h0p75.msh"
        reference_record = _run_worker_subprocess(
            "plate-r4", REFERENCE_SIZE_MM, plate_step, reference_mesh,
            plate_dir / "reference.json", reference_mode=True,
        )
        report["reference"] = {
            "size_mm": REFERENCE_SIZE_MM,
            "end_mean_ux_mm": reference_record["end_mean_ux_mm"],
            "elastic_solve_end_mean_ux_mm": reference_record["elastic_end_mean_ux_mm"],
            "wp1_reference_end_mean_mm": WP1_REFERENCE_END_MEAN_MM,
            "crosscheck_rel": abs(
                reference_record["end_mean_ux_mm"] - WP1_REFERENCE_END_MEAN_MM
            ) / WP1_REFERENCE_END_MEAN_MM,
            "tetrahedra": reference_record["tetrahedra"],
            "dofs": reference_record["dofs"],
            "mesh_wall_time_s": reference_record["mesh_wall_time_s"],
        }
        print("plate reference done", flush=True)
        for size in LEVELS_MM:
            record = _run_worker_subprocess(
                "plate-r4", size, plate_step, plate_dir / f"h{size:g}.msh",
                plate_dir / f"h{size:g}.json", reference_mesh_path=reference_mesh,
            )
            report["plate_levels"].append(record)
            print(f"plate h{size:g} done: {record['level']}", flush=True)
        report["gates"] = evaluate_gates(report["bar_levels"], report["plate_levels"])
        report["status"] = "passed" if report["gates"]["passed"] else "failed"
    finally:
        write_json(output / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--worker-case", choices=("bar", "plate-r4"))
    parser.add_argument("--worker-size", type=float)
    parser.add_argument("--worker-step", type=Path)
    parser.add_argument("--worker-mesh", type=Path)
    parser.add_argument("--worker-record", type=Path)
    parser.add_argument("--worker-reference-mesh", type=Path)
    parser.add_argument("--worker-reference", action="store_true")
    args = parser.parse_args()
    if args.worker:
        run_worker(
            args.worker_case, args.worker_size, args.worker_step,
            args.worker_mesh, args.worker_record, args.worker_reference_mesh,
            reference_mode=args.worker_reference,
        )
        return 0
    try:
        report = run(args.output)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({
        "status": report["status"],
        "gates": report.get("gates"),
        "bar": [
            {k: level[k] for k in ("level", "rel_true_error", "dwr_total_signed", "spearman_dwr")}
            for level in report["bar_levels"]
        ],
        "plate": [
            {k: level[k] for k in ("level", "rel_true_error", "spearman_dwr", "spearman_wp4")}
            for level in report["plate_levels"]
        ],
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
