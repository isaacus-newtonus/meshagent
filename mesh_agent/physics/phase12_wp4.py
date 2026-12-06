"""Phase 12 WP4 radiation boundary and extension assessment experiments."""

import argparse
import importlib.util
from pathlib import Path
import platform
import shutil
import time

import meshio
import numpy as np
import gmsh

from .calculix import find_ccx
from .conduction import verify_mesh
from .conduction_calculix import compare_heat_fields
from .conduction_radiation import solve_radiation, solve_radiation_heat
from .phase11_reference import digest, write_json, write_sha256sums
from .static_milestone import require

PROTOCOL_VERSION = "1.1"
LEVELS = ("h2p5", "h1p5")
TEMPERATURE_TOLERANCE_K = 1e-3
HEAT_FLUX_TOLERANCE = 1e-4


def assess_second_backend():
    netgen_spec = importlib.util.find_spec("netgen")
    netgen_meshing = importlib.util.find_spec("netgen.meshing")
    netgen_occ = importlib.util.find_spec("netgen.occ")
    snappy = shutil.which("snappyHexMesh")
    return {
        "gmsh": {
            "status": "available", "version": gmsh.__version__,
            "role": "current primary backend",
        },
        "netgen": {
            "status": "not_usable" if netgen_meshing is None else "candidate",
            "module_found": netgen_spec is not None,
            "meshing_module_found": netgen_meshing is not None,
            "occ_module_found": netgen_occ is not None,
            "reason": (
                "Installed 'netgen' distribution does not expose netgen.meshing/netgen.occ; "
                "it is not the Netgen FEM Python binding."
            ),
            "license_review": "GPL; compatibility and redistribution review required before adoption.",
        },
        "snappyhexmesh": {
            "status": "not_installed" if snappy is None else "available",
            "executable": snappy,
            "reason": "No executable on PATH; hex-dominant workflow not evaluated.",
        },
        "structured_box": {
            "status": "available_limited",
            "reason": "Existing backend supports only structured boxes, not STEP or local refinement.",
        },
        "recommendation": "Keep Gmsh as primary; validate a genuine Netgen FEM binding in an isolated environment before integration.",
    }


def external_case_candidates():
    return [
        {
            "name": "NIST STEP test resources",
            "status": "candidate_not_run",
            "strength": "Public geometry corpus with varied topology.",
            "blockers": ["Select a specific model", "Verify dataset license", "Define independent reference quantity"],
        },
        {
            "name": "NAFEMS elasticity benchmarks",
            "status": "candidate_not_run",
            "strength": "Published structural reference data.",
            "blockers": ["Confirm benchmark redistribution terms", "Match geometry, units and boundary conditions"],
        },
        {
            "name": "CalculiX example problems",
            "status": "candidate_not_run",
            "strength": "Solver-native input/output examples.",
            "blockers": ["Review example license", "Avoid solver-specific circular validation"],
        },
    ]


def run_radiation_level(level, output_dir, reference_archive, executable, timeout):
    output_dir.mkdir(parents=True, exist_ok=True)
    source = reference_archive / level / "mesh.msh"
    mesh_path = output_dir / "mesh.msh"
    shutil.copyfile(source, mesh_path)
    mesh, binding, audit = verify_mesh(mesh_path)
    started = time.perf_counter()
    basis, coefficients, heat_flux, scikit_result = solve_radiation(mesh, binding)
    scikit_result["solve_time_s"] = float(time.perf_counter() - started)
    scikit_result["mesh_sha256"] = audit["mesh_sha256"]
    scikit_result["tetrahedra"] = int(audit["metrics"]["tetrahedra"])
    started = time.perf_counter()
    calculix_result, metadata, _, calculix_temperature, calculix_heat_flux = solve_radiation_heat(
        mesh_path, output_dir / "calculix", executable, timeout,
    )
    calculix_result["solve_time_s"] = float(time.perf_counter() - started)
    comparison = compare_heat_fields(
        coefficients, heat_flux, calculix_temperature, calculix_heat_flux,
    )
    require(scikit_result["temperature_l2_error_k"] <= 0.05,
            f"Radiation temperature L2 error exceeds Gate at {level}")
    require(scikit_result["relative_heat_flow_error"] <= 1e-6,
            f"Radiation heat-flow error exceeds Gate at {level}")
    require(abs(scikit_result["energy_balance_residual_w"]) <= 1e-8,
            f"Radiation energy balance exceeds Gate at {level}")
    require(comparison["temperature_max_abs_difference_k"] <= TEMPERATURE_TOLERANCE_K,
            f"Radiation temperature cross-solver mismatch at {level}")
    require(comparison["heat_flux_max_relative_difference"] <= HEAT_FLUX_TOLERANCE,
            f"Radiation heat-flux cross-solver mismatch at {level}")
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
    protocol_path = Path(__file__).resolve().parents[2] / "docs" / "PHASE12_WP4_PROTOCOL.md"
    executable = find_ccx(ccx)
    report = {
        "status": "failed",
        "phase": 12,
        "work_package": "WP4 radiation and extension assessment",
        "protocol_version": PROTOCOL_VERSION,
        "protocol_sha256": digest(protocol_path) if protocol_path.is_file() else None,
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "meshio": meshio.__version__, "numpy": np.__version__,
            "calculix": executable,
        },
        "spec": {
            "levels": LEVELS,
            "temperature_tolerance_k": TEMPERATURE_TOLERANCE_K,
            "heat_flux_tolerance": HEAT_FLUX_TOLERANCE,
        },
        "radiation": {},
        "second_backend_assessment": assess_second_backend(),
        "external_case_candidates": external_case_candidates(),
    }
    try:
        for level in LEVELS:
            report["radiation"][level] = run_radiation_level(
                level, output / "radiation" / level,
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
        require(report["status"] == "passed", "Phase 12 WP4 report failed")
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 12 WP4 check passed: {args.output}")


if __name__ == "__main__":
    main()
