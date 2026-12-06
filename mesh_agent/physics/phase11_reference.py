"""Phase 11 WP1 reference convergence and target-integration diagnostics."""

import argparse
from functools import lru_cache
import json
import math
from pathlib import Path
import platform
import resource
import shutil
import sys
import time

import gmsh
import meshio
import numpy as np
import skfem

from .calculix import extract_results, find_ccx, parse_dat, run_ccx, write_static_input
from .static_milestone import (
    BAND, CASES, CENTER, E, LENGTH, NU, THICKNESS, TRACTION, WIDTH,
    digest, elastic_solve, generate_mesh, require, verified_mesh, write_json,
)

PROTOCOL_VERSION = "1.0"
REFERENCE_SIZES_MM = (("fine", 1.25), ("finer", 0.85), ("finest", 0.75))
TARGET_TOLERANCES = {"end_mean_ux_mm": 0.01, "annulus_mean_sigma_xx_mpa": 0.02}
INTEGRATION_ORDERS = (8, 12)
INTEGRATION_GATES = {
    "volume_relative_error": 0.002,
    "volume_refinement_delta": 0.0025,
    "stress_refinement_delta": 0.0005,
}
MAX_REFERENCE_TETRAHEDRA = 120_000
CROSS_SOLVER_TOLERANCE = 1e-6


def relative_difference(actual, expected):
    require(math.isfinite(actual) and math.isfinite(expected) and expected != 0,
            "Relative difference requires finite values and a nonzero reference")
    return float(abs(actual - expected) / abs(expected))


def process_peak_rss_mb():
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return float(value / (1024**2) if sys.platform == "darwin" else value / 1024)


@lru_cache(maxsize=None)
def duffy_rule(order):
    require(type(order) is int and order > 0, "Duffy order must be a positive integer")
    coordinates = (np.arange(order, dtype=float) + 0.5) / order
    u, v, w = np.meshgrid(coordinates, coordinates, coordinates, indexing="ij")
    barycentric = np.stack(
        (1 - u, u * (1 - v), u * v * (1 - w), u * v * w), axis=-1,
    ).reshape(-1, 4)
    weights = (u * u * v).ravel() / order**3
    weights *= (1.0 / 6.0) / weights.sum()
    return barycentric, weights


def annulus_integral(vertices, determinant, values, radius, *, order=12,
                     center=CENTER, band=BAND):
    """Integrate piecewise-constant tetrahedron values over the exact annulus."""
    vertices = np.asarray(vertices, dtype=float)
    determinant = np.asarray(determinant, dtype=float)
    values = np.asarray(values, dtype=float)
    require(vertices.ndim == 3 and vertices.shape[1:] == (4, 3),
            "Expected tetrahedron vertices with shape (cells, 4, 3)")
    require(determinant.shape == (len(vertices),) and values.shape == (len(vertices),),
            "Determinant and value arrays must match the tetrahedron count")
    require(np.all(np.isfinite(determinant) & (determinant > 0)),
            "Annulus integration requires positive finite tetrahedron determinants")
    require(np.all(np.isfinite(values)), "Annulus integration received nonfinite values")
    require(math.isfinite(radius) and radius > 0, "Annulus radius must be finite and positive")
    require(np.asarray(center).shape == (2,) and math.isfinite(band) and band > 0,
            "Annulus center and band are invalid")

    barycentric, weights = duffy_rule(order)
    volumes = np.empty(len(vertices), dtype=float)
    for start in range(0, len(vertices), 1024):
        stop = min(start + 1024, len(vertices))
        locations = np.einsum(
            "qk,ckd->cqd", barycentric, vertices[start:stop], optimize=True,
        )
        distance = np.hypot(
            locations[:, :, 0] - center[0], locations[:, :, 1] - center[1],
        )
        inside = (distance >= radius) & (distance <= radius + band)
        volumes[start:stop] = determinant[start:stop] * (inside @ weights)
    total_volume = float(volumes.sum())
    require(total_volume > 0, "Annulus integration volume is empty")
    return total_volume, float(values @ volumes / total_volume)


def integration_diagnostics(data, stress_by_element, radius, *, center=CENTER, band=BAND):
    tetra = data.cells_dict["tetra"]
    vertices = data.points[tetra]
    jacobian = (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1)
    determinant = np.linalg.det(jacobian)
    require(set(stress_by_element) == set(range(1, len(tetra) + 1)),
            "CalculiX stress table does not cover every tetrahedron")
    stress = np.array([
        np.mean([row[0] for row in stress_by_element[index + 1]])
        for index in range(len(tetra))
    ])

    first_order, second_order = INTEGRATION_ORDERS
    volume_n8, stress_n8 = annulus_integral(
        vertices, determinant, stress, radius, order=first_order, center=center, band=band,
    )
    volume_n12, stress_n12 = annulus_integral(
        vertices, determinant, stress, radius, order=second_order, center=center, band=band,
    )
    exact_volume = math.pi * ((radius + band)**2 - radius**2) * THICKNESS
    diagnostics = {
        "radius_mm": float(radius), "band_mm": float(band),
        "center_mm": [float(center[0]), float(center[1])],
        "exact_volume_mm3": float(exact_volume),
        "volume_n8_mm3": volume_n8, "volume_n12_mm3": volume_n12,
        "stress_n8_mpa": stress_n8, "stress_n12_mpa": stress_n12,
        "volume_relative_error": relative_difference(volume_n12, exact_volume),
        "volume_refinement_delta": relative_difference(volume_n12, volume_n8),
        "stress_refinement_delta": relative_difference(stress_n12, stress_n8),
    }
    diagnostics["gates"] = {
        "volume_relative_error": diagnostics["volume_relative_error"]
        <= INTEGRATION_GATES["volume_relative_error"],
        "volume_refinement_delta": diagnostics["volume_refinement_delta"]
        <= INTEGRATION_GATES["volume_refinement_delta"],
        "stress_refinement_delta": diagnostics["stress_refinement_delta"]
        <= INTEGRATION_GATES["stress_refinement_delta"],
    }
    return diagnostics


def solve_level(step, mesh_path, radius, size, workdir, executable, timeout,
                mesh_generator=generate_mesh, require_integration_gate=True):
    workdir.mkdir(parents=True)
    cpu_started = time.process_time()
    wall_started = time.perf_counter()
    mesh_started = time.perf_counter()
    mesh_generator(step, mesh_path, radius, size)
    mesh_time_s = time.perf_counter() - mesh_started

    mesh, binding, audit = verified_mesh(mesh_path, radius)
    tetrahedra = int(audit["metrics"]["tetrahedra"])
    require(tetrahedra <= MAX_REFERENCE_TETRAHEDRA,
            f"Reference mesh has {tetrahedra} tetrahedra, above {MAX_REFERENCE_TETRAHEDRA}")
    input_path = workdir / "job.inp"
    metadata = write_static_input(mesh_path, input_path, radius)
    solve_started = time.perf_counter()
    dat_path, _ = run_ccx(input_path, workdir, executable, timeout)
    solve_time_s = time.perf_counter() - solve_started
    result = extract_results(mesh_path, radius, dat_path)

    integration = None
    targets = {"end_mean_ux_mm": float(result["end_mean_ux_mm"])}
    if radius:
        data = meshio.gmsh.read(mesh_path)
        integration = integration_diagnostics(data, parse_dat(dat_path)["stresses"], radius)
        if require_integration_gate:
            require(all(integration["gates"].values()),
                    f"Annulus integration gate failed: {integration['gates']}")
        targets["annulus_mean_sigma_xx_mpa"] = integration["stress_n12_mpa"]

    cost = {
        "mesh_wall_time_s": float(mesh_time_s),
        "solve_wall_time_s": float(solve_time_s),
        "total_wall_time_s": float(time.perf_counter() - wall_started),
        "cpu_time_s": float(time.process_time() - cpu_started),
        "process_peak_rss_mb": process_peak_rss_mb(),
        "mesh_file_bytes": int(mesh_path.stat().st_size),
    }
    record = {
        "level": mesh_path.stem,
        "global_size_mm": float(size),
        "mesh_sha256": digest(mesh_path),
        "tetrahedra": tetrahedra,
        "dofs": int(result["dofs"]),
        "targets": targets,
        "integration": integration,
        "cost": cost,
    }
    write_json(workdir / "result.json", {
        "metadata": metadata, "audit": audit, "solver_result": result,
        "targets": targets, "integration": integration, "cost": cost,
    })
    return record, mesh, binding, result


def crosscheck_scikit(mesh, binding, radius, calculix_result):
    result = elastic_solve(mesh, binding, radius)
    fields = ["end_mean_ux_mm"]
    if radius:
        fields.append("annulus_mean_sigma_xx_mpa")
    differences = {
        field: relative_difference(float(calculix_result[field]), float(result[field]))
        for field in fields
    }
    require(max(differences.values()) <= CROSS_SOLVER_TOLERANCE,
            f"CalculiX/scikit-fem cross-check failed: {differences}")
    return {"scikit_result": result, "relative_differences": differences}


def summarize_reference(records):
    require(len(records) == len(REFERENCE_SIZES_MM),
            "Reference summary requires exactly three refinement levels")
    summary = {}
    for field, tolerance in TARGET_TOLERANCES.items():
        values = [float(record["targets"][field]) for record in records]
        reference = values[-1]
        delta_1 = float(abs(values[1] - values[0]) / abs(reference))
        delta_2 = float(abs(values[2] - values[1]) / abs(reference))
        uncertainty = max(delta_1, delta_2)
        require(uncertainty <= tolerance,
                f"Reference uncertainty for {field} is {uncertainty:.3%}, above {tolerance:.3%}")
        levels = {}
        for record, value in zip(records, values):
            error = float(abs(value - reference) / abs(reference))
            integration_uncertainty = (
                float(record["integration"]["stress_refinement_delta"])
                if field == "annulus_mean_sigma_xx_mpa" else 0.0
            )
            margin = error + uncertainty + integration_uncertainty
            levels[record["level"]] = {
                "value": value,
                "relative_error_to_reference": error,
                "integration_uncertainty": integration_uncertainty,
                "decision_margin": margin,
                "accuracy_met": margin <= tolerance,
            }
        summary[field] = {
            "reference_value": reference,
            "delta_fine_to_finer": delta_1,
            "delta_finer_to_finest": delta_2,
            "reference_uncertainty": uncertainty,
            "tolerance": tolerance,
            "levels": levels,
        }
    return summary


def run_case(name, radius, source_archive, source_report, output, executable, timeout):
    case_dir = output / name
    case_dir.mkdir()
    source_step = source_archive / name / "geometry.step"
    expected_hash = source_report["cases"][name]["step_sha256"]
    require(digest(source_step) == expected_hash, f"Phase 8 STEP hash mismatch for {name}")
    step = case_dir / "geometry.step"
    shutil.copyfile(source_step, step)

    sizes = REFERENCE_SIZES_MM if radius else (("fine", REFERENCE_SIZES_MM[0][1]),)
    records = []
    crosscheck = None
    for index, (level, size) in enumerate(sizes):
        level_dir = case_dir / level
        mesh_path = case_dir / f"{level}.msh"
        record, mesh, binding, calculix_result = solve_level(
            step, mesh_path, radius, size, level_dir, executable, timeout,
        )
        records.append(record)
        if index == 0:
            crosscheck = crosscheck_scikit(mesh, binding, radius, calculix_result)
        del mesh, binding, calculix_result

    if radius:
        summary = summarize_reference(records)
    else:
        exact = TRACTION * LENGTH / E
        error = relative_difference(records[0]["targets"]["end_mean_ux_mm"], exact)
        require(error <= CROSS_SOLVER_TOLERANCE,
                f"Bar analytic displacement error is {error:.3g}")
        summary = {
            "end_mean_ux_mm": {
                "reference_value": float(exact),
                "analytic_relative_error": error,
                "tolerance": CROSS_SOLVER_TOLERANCE,
                "levels": {
                    records[0]["level"]: {
                        "value": records[0]["targets"]["end_mean_ux_mm"],
                        "relative_error_to_reference": error,
                        "accuracy_met": error <= CROSS_SOLVER_TOLERANCE,
                    },
                },
            },
        }

    report = {
        "status": "passed",
        "case": name,
        "radius_mm": float(radius),
        "step_sha256": digest(step),
        "levels": records,
        "crosscheck": crosscheck,
        "summary": summary,
    }
    write_json(case_dir / "report.json", report)
    return report


def write_sha256sums(output):
    lines = []
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            lines.append(f"{digest(path)}  {path.relative_to(output)}")
    (output / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(output, phase8_archive, ccx=None, timeout=300):
    output = Path(output)
    output.mkdir(parents=True)
    phase8_archive = Path(phase8_archive)
    source_report_path = phase8_archive / "report.json"
    source_report = json.loads(source_report_path.read_text(encoding="utf-8"))
    require(source_report.get("status") == "passed", "Phase 8 source archive is not passing")
    protocol_path = Path(__file__).resolve().parents[2] / "docs" / "PHASE11_PROTOCOL.md"
    report = {
        "status": "failed",
        "phase": 11,
        "work_package": "WP1 reference convergence and target integration",
        "protocol_version": PROTOCOL_VERSION,
        "protocol_sha256": digest(protocol_path) if protocol_path.is_file() else None,
        "source_report_sha256": digest(source_report_path),
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "gmsh": gmsh.__version__, "scikit_fem": skfem.__version__,
            "meshio": meshio.__version__, "numpy": np.__version__,
        },
        "spec": {
            "units": "N-mm-MPa", "solver": "CalculiX C3D4",
            "crosscheck_solver": "scikit-fem P1 tetrahedra",
            "reference_sizes_mm": REFERENCE_SIZES_MM,
            "target_tolerances": TARGET_TOLERANCES,
            "integration_orders": INTEGRATION_ORDERS,
            "integration_gates": INTEGRATION_GATES,
            "max_reference_tetrahedra": MAX_REFERENCE_TETRAHEDRA,
            "cross_solver_tolerance": CROSS_SOLVER_TOLERANCE,
            "youngs_modulus_mpa": E, "poisson_ratio": NU,
            "traction_mpa": TRACTION, "box_mm": [LENGTH, WIDTH, THICKNESS],
        },
        "cases": {},
    }
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("Mesh.RandomSeed", 1)
    try:
        executable = find_ccx(ccx)
        report["environment"]["calculix"] = executable
        for name, radius in CASES.items():
            report["cases"][name] = run_case(
                name, radius, phase8_archive, source_report, output, executable, timeout,
            )
        report["status"] = "passed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        gmsh.finalize()
        write_json(output / "report.json", report)
        write_sha256sums(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New directory for Phase 11 evidence")
    parser.add_argument("--phase8-archive", type=Path, default=Path("artifacts/phase8/v1"))
    parser.add_argument("--ccx", help="CalculiX executable override")
    parser.add_argument("--timeout", type=int, default=300, help="Per-level solver timeout in seconds")
    args = parser.parse_args()
    try:
        run(args.output, args.phase8_archive, args.ccx, args.timeout)
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 11 WP1 reference check passed: {args.output}")


if __name__ == "__main__":
    main()
