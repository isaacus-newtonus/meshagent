"""Phase 12 WP2 conduction cross-solver and revision migration experiments."""

import argparse
import json
import math
from pathlib import Path
import platform
import shutil
import time

import gmsh
import meshio
import numpy as np

from ..geometry3d import analyze_step
from .calculix import find_ccx
from .conduction import (
    CONDUCTIVITY, T_COLD, T_HOT, element_heat_flux, generate_perforated_mesh,
    solve_conduction, verify_mesh, verify_perforated_mesh,
)
from .conduction_calculix import compare_heat_fields, solve_heat
from .phase11_reference import digest, write_json, write_sha256sums
from .static_milestone import require
from .static_revision import PlateTemplate, bind_template, export_transformed_step

PROTOCOL_VERSION = "1.0"
CASES = ("plate-r4", "plate-r6")
MESH_SIZE_MM = 1.8
TEMPERATURE_TOLERANCE_K = 1e-4
HEAT_FLUX_TOLERANCE = 1e-5


def compare_case(case, mesh_path, output_dir, executable, timeout, *, analytic_bar):
    output_dir.mkdir(parents=True, exist_ok=True)
    if analytic_bar:
        mesh, binding, audit = verify_mesh(mesh_path)
    else:
        radius = 4.0 if case == "plate-r4" else 6.0
        mesh, binding, audit = verify_perforated_mesh(mesh_path, radius)
    started = time.perf_counter()
    basis, coefficients, scikit_result = solve_conduction(
        mesh, binding, analytic_bar=analytic_bar,
    )
    scikit_result["solve_time_s"] = float(time.perf_counter() - started)
    scikit_result["mesh_sha256"] = audit["mesh_sha256"]
    scikit_result["tetrahedra"] = int(audit["metrics"]["tetrahedra"])
    scikit_heat_flux = element_heat_flux(basis, coefficients, CONDUCTIVITY)

    started = time.perf_counter()
    calculix_result, metadata, _, calculix_temperature, calculix_heat_flux = solve_heat(
        mesh_path, output_dir / "calculix", executable, timeout,
    )
    calculix_result["solve_time_s"] = float(time.perf_counter() - started)
    comparison = compare_heat_fields(
        coefficients, scikit_heat_flux, calculix_temperature, calculix_heat_flux,
    )
    require(comparison["temperature_max_abs_difference_k"] <= TEMPERATURE_TOLERANCE_K,
            f"Temperature cross-solver mismatch for {case}: {comparison}")
    require(comparison["heat_flux_max_relative_difference"] <= HEAT_FLUX_TOLERANCE,
            f"Heat-flux cross-solver mismatch for {case}: {comparison}")
    require(abs(scikit_result["energy_balance_residual_w"]) <= 1e-8,
            f"scikit-fem energy balance failed for {case}")
    if analytic_bar:
        require(scikit_result["relative_heat_flow_error"] <= 1e-8,
                f"scikit-fem analytic heat-flow check failed for {case}")
        analytic_flux = CONDUCTIVITY * (T_HOT - T_COLD) / 40.0
        require(math.isclose(calculix_result["mean_heat_flux_x_w_per_mm2"],
                             analytic_flux, rel_tol=HEAT_FLUX_TOLERANCE),
                f"CalculiX analytic heat-flux check failed for {case}")
    report = {
        "status": "passed",
        "case": case,
        "analytic_bar": bool(analytic_bar),
        "mesh_sha256": audit["mesh_sha256"],
        "tetrahedra": int(audit["metrics"]["tetrahedra"]),
        "scikit_result": scikit_result,
        "calculix_result": calculix_result,
        "calculix_metadata": metadata,
        "comparison": comparison,
    }
    write_json(output_dir / "result.json", report)
    return report


def run_bar_crosscheck(output, reference_archive, executable, timeout):
    bar_dir = output / "bar"
    bar_dir.mkdir()
    reports = {}
    for level in ("h2p5", "h1p5"):
        level_dir = bar_dir / level
        level_dir.mkdir()
        source = reference_archive / level / "mesh.msh"
        mesh_path = level_dir / "mesh.msh"
        shutil.copyfile(source, mesh_path)
        reports[level] = compare_case(
            "bar", mesh_path, level_dir, executable, timeout, analytic_bar=True,
        )
    return reports


def run_perforated_case(case, output, executable, timeout):
    case_dir = output / case
    case_dir.mkdir()
    radius = 4.0 if case == "plate-r4" else 6.0
    template = PlateTemplate(radius)
    step = export_transformed_step(case_dir / "geometry.step", template)
    analysis = analyze_step(step)
    cad_binding = bind_template(analysis, template)
    write_json(case_dir / "design.json", template.to_dict())
    write_json(case_dir / "geometry.json", analysis)
    write_json(case_dir / "cad-binding.json", cad_binding)
    mesh_path = case_dir / "mesh.msh"
    started = time.perf_counter()
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.RandomSeed", 1)
        generate_perforated_mesh(step, mesh_path, radius, MESH_SIZE_MM)
    finally:
        gmsh.finalize()
    mesh_time = float(time.perf_counter() - started)
    result = compare_case(
        case, mesh_path, case_dir, executable, timeout, analytic_bar=False,
    )
    _, mesh_binding, _ = verify_perforated_mesh(mesh_path, radius)
    name_map = {
        "fixed_end": "hot_end", "load_end": "cold_end",
        "y_min": "y_min", "y_max": "y_max", "z_min": "z_min", "z_max": "z_max",
        "bore": "bore",
    }
    evidence = {}
    for source_name, target_name in name_map.items():
        cad = cad_binding["regions"][source_name]
        mesh_region = mesh_binding[target_name]
        evidence[target_name] = {
            "cad_region": source_name,
            "cad_face_tags": cad["selected_tags"],
            "cad_area_mm2": cad["cad_area_mm2"],
            "mapping_type": cad["mapping_type"],
            "mesh_physical_group": mesh_region["physical_group"],
            "mesh_area_mm2": mesh_region["mesh_area_mm2"],
            "solver_facet_count": len(mesh_region["solver_facets"]),
        }
    write_json(case_dir / "binding-evidence.json", evidence)
    report = {
        **result,
        "step_sha256": digest(step),
        "mesh_time_s": mesh_time,
        "cad_binding": cad_binding,
        "binding_evidence": evidence,
    }
    write_json(case_dir / "report.json", report)
    return report


def run(output, reference_archive=Path("artifacts/phase12/v1"), ccx=None, timeout=300):
    output = Path(output)
    output.mkdir(parents=True)
    reference_archive = Path(reference_archive)
    protocol_path = Path(__file__).resolve().parents[2] / "docs" / "PHASE12_WP2_PROTOCOL.md"
    executable = find_ccx(ccx)
    report = {
        "status": "failed",
        "phase": 12,
        "work_package": "WP2 conduction cross-solver and revision migration",
        "protocol_version": PROTOCOL_VERSION,
        "protocol_sha256": digest(protocol_path) if protocol_path.is_file() else None,
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "gmsh": gmsh.__version__, "meshio": meshio.__version__,
            "numpy": np.__version__, "calculix": executable,
        },
        "spec": {
            "conductivity_w_per_mm_k": CONDUCTIVITY,
            "hot_temperature_k": T_HOT, "cold_temperature_k": T_COLD,
            "mesh_size_mm": MESH_SIZE_MM,
            "temperature_tolerance_k": TEMPERATURE_TOLERANCE_K,
            "heat_flux_tolerance": HEAT_FLUX_TOLERANCE,
            "cases": CASES,
        },
        "bar": {},
        "cases": {},
    }
    try:
        report["bar"] = run_bar_crosscheck(
            output, reference_archive, executable, timeout,
        )
        for case in CASES:
            report["cases"][case] = run_perforated_case(
                case, output, executable, timeout,
            )
        report["status"] = "passed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        write_json(output / "report.json", report)
        write_sha256sums(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--reference-archive", type=Path,
                        default=Path("artifacts/phase12/v1"))
    parser.add_argument("--ccx")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    try:
        report = run(args.output, args.reference_archive, args.ccx, args.timeout)
        require(report["status"] == "passed", "Phase 12 WP2 report failed")
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 12 WP2 check passed: {args.output}")


if __name__ == "__main__":
    main()
