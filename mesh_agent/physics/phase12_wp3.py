"""Phase 12 WP3 manufactured and convective conduction experiments."""

import argparse
from pathlib import Path
import platform
import shutil
import time

import meshio
import numpy as np

from .calculix import find_ccx
from .conduction import verify_mesh
from .conduction_convection import solve_convection, solve_convection_heat
from .conduction_calculix import compare_heat_fields, solve_manufactured_heat
from .conduction_manufactured import BODY_FLUX, solve_manufactured
from .phase11_reference import digest, write_json, write_sha256sums
from .static_milestone import require

PROTOCOL_VERSION = "1.1"
LEVELS = ("h2p5", "h1p5")
TEMPERATURE_TOLERANCE_K = 1e-4
HEAT_FLUX_TOLERANCE = 1e-5


def run_manufactured_level(level, output_dir, reference_archive, executable, timeout):
    output_dir.mkdir(parents=True, exist_ok=True)
    source = reference_archive / level / "mesh.msh"
    mesh_path = output_dir / "mesh.msh"
    shutil.copyfile(source, mesh_path)
    mesh, binding, audit = verify_mesh(mesh_path)
    started = time.perf_counter()
    basis, coefficients, heat_flux, scikit_result = solve_manufactured(mesh)
    scikit_result["solve_time_s"] = float(time.perf_counter() - started)
    scikit_result["mesh_sha256"] = audit["mesh_sha256"]
    scikit_result["tetrahedra"] = int(audit["metrics"]["tetrahedra"])
    started = time.perf_counter()
    calculix_result, metadata, _, calculix_temperature, calculix_heat_flux = solve_manufactured_heat(
        mesh_path, output_dir / "calculix", executable, timeout,
    )
    calculix_result["solve_time_s"] = float(time.perf_counter() - started)
    comparison = compare_heat_fields(
        coefficients, heat_flux, calculix_temperature, calculix_heat_flux,
    )
    require(scikit_result["temperature_l2_error_k"] <= 0.05,
            f"Manufactured temperature L2 error exceeds Gate at {level}")
    require(scikit_result["temperature_h1_error_k_per_mm"] <= 0.02,
            f"Manufactured temperature H1 error exceeds Gate at {level}")
    require(abs(scikit_result["energy_balance_residual_w"]) <= 1e-8,
            f"Manufactured energy balance exceeds Gate at {level}")
    require(comparison["temperature_max_abs_difference_k"] <= TEMPERATURE_TOLERANCE_K,
            f"Manufactured temperature cross-solver mismatch at {level}")
    require(comparison["heat_flux_max_relative_difference"] <= HEAT_FLUX_TOLERANCE,
            f"Manufactured heat-flux cross-solver mismatch at {level}")
    report = {
        "status": "passed", "level": level, "body_flux_w_per_mm3": BODY_FLUX,
        "mesh_sha256": audit["mesh_sha256"],
        "tetrahedra": int(audit["metrics"]["tetrahedra"]),
        "scikit_result": scikit_result, "calculix_result": calculix_result,
        "calculix_metadata": metadata, "comparison": comparison,
    }
    write_json(output_dir / "result.json", report)
    return report


def run_convection_level(level, output_dir, reference_archive, executable, timeout):
    output_dir.mkdir(parents=True, exist_ok=True)
    source = reference_archive / level / "mesh.msh"
    mesh_path = output_dir / "mesh.msh"
    shutil.copyfile(source, mesh_path)
    mesh, binding, audit = verify_mesh(mesh_path)
    started = time.perf_counter()
    basis, coefficients, heat_flux, scikit_result = solve_convection(mesh, binding)
    scikit_result["solve_time_s"] = float(time.perf_counter() - started)
    scikit_result["mesh_sha256"] = audit["mesh_sha256"]
    scikit_result["tetrahedra"] = int(audit["metrics"]["tetrahedra"])
    started = time.perf_counter()
    calculix_result, metadata, _, calculix_temperature, calculix_heat_flux = solve_convection_heat(
        mesh_path, output_dir / "calculix", executable, timeout,
    )
    calculix_result["solve_time_s"] = float(time.perf_counter() - started)
    comparison = compare_heat_fields(
        coefficients, heat_flux, calculix_temperature, calculix_heat_flux,
    )
    require(scikit_result["temperature_l2_error_k"] <= 0.05,
            f"Convection temperature L2 error exceeds Gate at {level}")
    require(scikit_result["relative_heat_flow_error"] <= 1e-6,
            f"Convection heat-flow error exceeds Gate at {level}")
    require(abs(scikit_result["energy_balance_residual_w"]) <= 1e-8,
            f"Convection energy balance exceeds Gate at {level}")
    require(comparison["temperature_max_abs_difference_k"] <= TEMPERATURE_TOLERANCE_K,
            f"Convection temperature cross-solver mismatch at {level}")
    require(comparison["heat_flux_max_relative_difference"] <= HEAT_FLUX_TOLERANCE,
            f"Convection heat-flux cross-solver mismatch at {level}")
    report = {
        "status": "passed", "level": level,
        "mesh_sha256": audit["mesh_sha256"],
        "tetrahedra": int(audit["metrics"]["tetrahedra"]),
        "scikit_result": scikit_result, "calculix_result": calculix_result,
        "calculix_metadata": metadata, "comparison": comparison,
    }
    write_json(output_dir / "result.json", report)
    return report


def run(output, reference_archive=Path("artifacts/phase12/v1"), ccx=None, timeout=300):
    output = Path(output)
    output.mkdir(parents=True)
    reference_archive = Path(reference_archive)
    protocol_path = Path(__file__).resolve().parents[2] / "docs" / "PHASE12_WP3_PROTOCOL.md"
    executable = find_ccx(ccx)
    report = {
        "status": "failed",
        "phase": 12,
        "work_package": "WP3 manufactured and convective conduction",
        "protocol_version": PROTOCOL_VERSION,
        "protocol_sha256": digest(protocol_path) if protocol_path.is_file() else None,
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "meshio": meshio.__version__, "numpy": np.__version__,
            "calculix": executable,
        },
        "spec": {
            "levels": LEVELS, "body_flux_w_per_mm3": BODY_FLUX,
            "temperature_tolerance_k": TEMPERATURE_TOLERANCE_K,
            "heat_flux_tolerance": HEAT_FLUX_TOLERANCE,
        },
        "manufactured": {},
        "convection": {},
    }
    try:
        for level in LEVELS:
            report["manufactured"][level] = run_manufactured_level(
                level, output / "manufactured" / level,
                reference_archive, executable, timeout,
            )
            report["convection"][level] = run_convection_level(
                level, output / "convection" / level,
                reference_archive, executable, timeout,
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
        require(report["status"] == "passed", "Phase 12 WP3 report failed")
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 12 WP3 check passed: {args.output}")


if __name__ == "__main__":
    main()
