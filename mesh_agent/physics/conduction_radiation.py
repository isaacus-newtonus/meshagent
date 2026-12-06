"""Nonlinear surface-radiation conduction benchmark for Phase 12 WP4."""

import math
from pathlib import Path

import meshio
import numpy as np
from scipy.optimize import brentq
from skfem import (
    Basis, BilinearForm, ElementTetP1, FacetBasis, LinearForm, asm, solve,
)
from skfem.helpers import dot

from .calculix import run_ccx
from .conduction import CONDUCTIVITY, LENGTH, THICKNESS, WIDTH, element_heat_flux
from .conduction_calculix import _format_float, _surface_nodes, extract_heat_results
from .conduction_convection import _cold_face_map
from .static_milestone import digest, require, write_json

HOT_TEMPERATURE = 373.15
SINK_TEMPERATURE = 300.0
EMISSIVITY = 0.8
STEFAN_BOLTZMANN = 5.670374419e-14
SURFACE_AREA = WIDTH * THICKNESS


def analytic_surface_temperature():
    def residual(surface_temperature):
        conduction = CONDUCTIVITY * (HOT_TEMPERATURE - surface_temperature) / LENGTH
        radiation = EMISSIVITY * STEFAN_BOLTZMANN * (
            surface_temperature**4 - SINK_TEMPERATURE**4
        )
        return conduction - radiation
    return float(brentq(residual, SINK_TEMPERATURE, HOT_TEMPERATURE))


def analytic_heat_flux():
    return CONDUCTIVITY * (HOT_TEMPERATURE - analytic_surface_temperature()) / LENGTH


def exact_temperature(x):
    surface_temperature = analytic_surface_temperature()
    return HOT_TEMPERATURE + (surface_temperature - HOT_TEMPERATURE) * np.asarray(x) / LENGTH


def solve_radiation(mesh, binding, *, emissivity=EMISSIVITY,
                    sink_temperature=SINK_TEMPERATURE,
                    hot_temperature=HOT_TEMPERATURE,
                    stefan_boltzmann=STEFAN_BOLTZMANN):
    require(0 <= emissivity <= 1, "Emissivity must be between 0 and 1")
    require(math.isfinite(sink_temperature) and sink_temperature > 0,
            "Radiation sink temperature must be positive absolute temperature")
    require(math.isfinite(hot_temperature) and hot_temperature > 0,
            "Radiation hot temperature must be positive absolute temperature")
    require(math.isfinite(stefan_boltzmann) and stefan_boltzmann > 0,
            "Stefan-Boltzmann constant must be positive")

    @BilinearForm
    def stiffness(u, v, w):
        return CONDUCTIVITY * dot(u.grad, v.grad)

    basis = Basis(mesh, ElementTetP1())
    matrix = asm(stiffness, basis)
    radiation_basis = FacetBasis(
        mesh, ElementTetP1(), facets=binding["cold_end"]["solver_facets"],
    )
    hot_dofs = np.atleast_1d(basis.get_dofs(binding["hot_end"]["solver_facets"]).all())
    require(len(hot_dofs) > 0, "Radiation hot boundary is empty")
    coefficients = exact_temperature(basis.doflocs[0])
    coefficients[hot_dofs] = hot_temperature
    free = np.setdiff1d(np.arange(basis.N), hot_dofs)

    for iteration in range(30):
        temperature = radiation_basis.interpolate(coefficients)

        @LinearForm
        def radiation_residual(v, w):
            return emissivity * stefan_boltzmann * (temperature**4 - sink_temperature**4) * v

        @BilinearForm
        def radiation_tangent(u, v, w):
            return 4 * emissivity * stefan_boltzmann * temperature**3 * u * v

        residual = matrix @ coefficients + asm(radiation_residual, radiation_basis)
        tangent = matrix + asm(radiation_tangent, radiation_basis)
        correction = np.zeros(basis.N)
        correction[free] = solve(tangent[free][:, free], -residual[free])
        coefficients += correction
        coefficients[hot_dofs] = hot_temperature
        require(np.all(np.isfinite(coefficients)), "Radiation solution is nonfinite")
        if np.linalg.norm(correction, ord=np.inf) < 1e-10:
            break
    else:
        raise ValueError("Radiation Newton iteration did not converge")

    quadrature = Basis(mesh, ElementTetP1(), intorder=5)
    numerical = quadrature.interpolate(coefficients)
    exact = exact_temperature(quadrature.global_coordinates()[0])
    l2_error = float(np.sqrt(np.sum(quadrature.dx * (numerical - exact)**2)))
    heat_flux = element_heat_flux(basis, coefficients, CONDUCTIVITY)
    temperature = radiation_basis.interpolate(coefficients)
    radiation_heat_flow = float(
        emissivity * stefan_boltzmann
        * np.sum(radiation_basis.dx * (temperature**4 - sink_temperature**4))
    )
    residual = matrix @ coefficients + asm(radiation_residual, radiation_basis)
    hot_reaction = float(residual[hot_dofs].sum())
    analytic_flux = CONDUCTIVITY * (hot_temperature - analytic_surface_temperature()) / LENGTH
    analytic_heat_flow = analytic_flux * SURFACE_AREA
    result = {
        "dofs": int(basis.N),
        "newton_iterations": int(iteration + 1),
        "temperature_l2_error_k": l2_error,
        "temperature_min_k": float(coefficients.min()),
        "temperature_max_k": float(coefficients.max()),
        "analytic_surface_temperature_k": float(analytic_surface_temperature()),
        "hot_reaction_w": hot_reaction,
        "radiation_heat_flow_w": radiation_heat_flow,
        "energy_balance_residual_w": float(hot_reaction - radiation_heat_flow),
        "analytic_heat_flux_w_per_mm2": float(analytic_flux),
        "analytic_total_heat_flow_w": float(analytic_heat_flow),
        "relative_heat_flow_error": float(abs(hot_reaction - analytic_heat_flow) / analytic_heat_flow),
    }
    return basis, coefficients, heat_flux, result


def write_radiation_heat_input(mesh_path, input_path, *, emissivity=EMISSIVITY,
                               sink_temperature=SINK_TEMPERATURE,
                               hot_temperature=HOT_TEMPERATURE,
                               stefan_boltzmann=STEFAN_BOLTZMANN):
    require(0 <= emissivity <= 1, "Emissivity must be between 0 and 1")
    require(math.isfinite(sink_temperature) and sink_temperature > 0,
            "Radiation sink temperature must be positive")
    require(math.isfinite(hot_temperature) and hot_temperature > 0,
            "Radiation hot temperature must be positive")
    require(math.isfinite(stefan_boltzmann) and stefan_boltzmann > 0,
            "Stefan-Boltzmann constant must be positive")
    data = meshio.gmsh.read(mesh_path)
    tetrahedra = data.cells_dict["tetra"]
    require(len(tetrahedra) > 0, "Radiation mesh has no tetrahedra")
    _surface_nodes(data, "hot_end")
    _surface_nodes(data, "cold_end")
    group_id = int(data.field_data["cold_end"][0])
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    cold_triangles = triangles[tags == group_id]
    face_map = _cold_face_map(data)
    radiation_faces = []
    for triangle in cold_triangles:
        key = tuple(sorted(int(node) for node in triangle))
        require(key in face_map, "Could not map cold boundary triangle to a tetrahedron face")
        radiation_faces.append(face_map[key])
    require(radiation_faces, "Radiation boundary has no element faces")

    lines = ["*HEADING", "MeshAgent Phase 12 radiation boundary", "*NODE, NSET=NALL"]
    lines.extend(
        f"{index + 1}, " + ", ".join(_format_float(value) for value in point)
        for index, point in enumerate(data.points)
    )
    lines.append("*ELEMENT, TYPE=DC3D4, ELSET=EALL")
    lines.extend(
        f"{index + 1}, " + ", ".join(str(int(node) + 1) for node in cell)
        for index, cell in enumerate(tetrahedra)
    )
    for name in data.field_data:
        if name == "solid":
            continue
        nodes = _surface_nodes(data, name)
        lines.append(f"*NSET, NSET={name.upper()}")
        values = [str(int(node)) for node in nodes]
        lines.extend(", ".join(values[index:index + 16])
                     for index in range(0, len(values), 16))
    lines.extend([
        "*MATERIAL, NAME=STEEL",
        "*CONDUCTIVITY",
        _format_float(CONDUCTIVITY),
        "*SOLID SECTION, ELSET=EALL, MATERIAL=STEEL",
        f"*PHYSICAL CONSTANTS, ABSOLUTE ZERO=0, STEFAN BOLTZMANN={_format_float(stefan_boltzmann)}",
        "*INITIAL CONDITIONS, TYPE=TEMPERATURE",
        "NALL, 0.",
        "*STEP",
        "*HEAT TRANSFER, STEADY STATE",
        "1., 1.",
        "*BOUNDARY",
        f"HOT_END, 11, 11, {_format_float(hot_temperature)}",
        "*RADIATE",
    ])
    for element, face in radiation_faces:
        lines.append(
            f"{element}, R{face}, {_format_float(sink_temperature)}, "
            f"{_format_float(emissivity)}",
        )
    lines.extend([
        "*NODE PRINT, NSET=NALL",
        "NT",
        "*EL PRINT, ELSET=EALL",
        "HFL",
        "*END STEP",
    ])
    input_path = Path(input_path)
    input_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "mesh_sha256": digest(mesh_path),
        "tetrahedra": int(len(tetrahedra)),
        "nodes": int(len(data.points)),
        "radiation_face_count": len(radiation_faces),
        "emissivity": float(emissivity),
        "sink_temperature_k": float(sink_temperature),
        "hot_temperature_k": float(hot_temperature),
        "stefan_boltzmann_w_per_mm2_k4": float(stefan_boltzmann),
    }


def validate_radiation_heat_input(input_path, *, emissivity=EMISSIVITY,
                                  sink_temperature=SINK_TEMPERATURE,
                                  stefan_boltzmann=STEFAN_BOLTZMANN):
    lines = Path(input_path).read_text(encoding="utf-8").splitlines()
    upper = [line.strip().upper() for line in lines]
    require("*ELEMENT, TYPE=DC3D4, ELSET=EALL" in upper,
            "Radiation input must use DC3D4")
    constants_line = next((line for line in upper if line.startswith("*PHYSICAL CONSTANTS")), None)
    require(constants_line is not None, "Radiation input is missing physical constants")
    constants = constants_line.replace(" ", "")
    require("ABSOLUTEZERO=0" in constants, "Radiation absolute zero must be 0 K")
    require(f"STEFANBOLTZMANN={_format_float(stefan_boltzmann)}".upper() in constants,
            "Radiation Stefan-Boltzmann constant mismatch")
    require("*RADIATE" in upper, "Radiation input is missing RADIATE")
    radiation_index = upper.index("*RADIATE")
    face_count = 0
    for line in lines[radiation_index + 1:]:
        if line.strip().startswith("*"):
            break
        if line.strip():
            element, label, sink, epsilon = (part.strip() for part in line.split(","))
            require(label.upper().startswith("R") and int(element) > 0,
                    "Invalid radiation face record")
            require(math.isclose(float(sink), sink_temperature, rel_tol=1e-12),
                    "Radiation sink temperature mismatch")
            require(math.isclose(float(epsilon), emissivity, rel_tol=1e-12),
                    "Radiation emissivity mismatch")
            face_count += 1
    require(face_count > 0, "Radiation input has no radiation faces")
    return {"radiation_face_count": face_count, "emissivity": float(emissivity),
            "sink_temperature_k": float(sink_temperature),
            "stefan_boltzmann_w_per_mm2_k4": float(stefan_boltzmann)}


def solve_radiation_heat(mesh_path, workdir, executable=None, timeout=300, *,
                         emissivity=EMISSIVITY, sink_temperature=SINK_TEMPERATURE,
                         hot_temperature=HOT_TEMPERATURE,
                         stefan_boltzmann=STEFAN_BOLTZMANN):
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    input_path = workdir / "job.inp"
    metadata = write_radiation_heat_input(
        mesh_path, input_path, emissivity=emissivity,
        sink_temperature=sink_temperature, hot_temperature=hot_temperature,
        stefan_boltzmann=stefan_boltzmann,
    )
    metadata["input_validation"] = validate_radiation_heat_input(
        input_path, emissivity=emissivity, sink_temperature=sink_temperature,
        stefan_boltzmann=stefan_boltzmann,
    )
    dat_path, stdout = run_ccx(input_path, workdir, executable, timeout)
    result, temperature, heat_flux = extract_heat_results(mesh_path, dat_path)
    result["mesh_sha256"] = metadata["mesh_sha256"]
    result["tetrahedra"] = metadata["tetrahedra"]
    write_json(workdir / "result.json", {"metadata": metadata, "result": result})
    return result, metadata, stdout, temperature, heat_flux
