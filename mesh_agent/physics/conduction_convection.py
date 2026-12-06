"""Steady conduction with a Robin convection boundary for Phase 12 WP3."""

import math
from pathlib import Path

import meshio
import numpy as np
from skfem import (
    Basis, BilinearForm, ElementTetP1, FacetBasis, LinearForm, asm, condense,
    solve,
)
from skfem.helpers import dot

from .calculix import run_ccx
from .conduction import CONDUCTIVITY, LENGTH, THICKNESS, WIDTH, element_heat_flux
from .conduction_calculix import _format_float, _surface_nodes, extract_heat_results
from .static_milestone import digest, require, write_json

FILM_COEFFICIENT = 0.01
HOT_TEMPERATURE = 100.0
SINK_TEMPERATURE = 0.0


def exact_heat_flux():
    return (HOT_TEMPERATURE - SINK_TEMPERATURE) / (LENGTH / CONDUCTIVITY + 1.0 / FILM_COEFFICIENT)


def exact_temperature(x):
    return HOT_TEMPERATURE - exact_heat_flux() * np.asarray(x, dtype=float) / CONDUCTIVITY


def solve_convection(mesh, binding, *, film_coefficient=FILM_COEFFICIENT,
                     hot_temperature=HOT_TEMPERATURE, sink_temperature=SINK_TEMPERATURE):
    require(math.isfinite(film_coefficient) and film_coefficient > 0,
            "Film coefficient must be finite and positive")
    require(math.isfinite(hot_temperature) and math.isfinite(sink_temperature),
            "Convection temperatures must be finite")

    @BilinearForm
    def stiffness(u, v, w):
        return CONDUCTIVITY * dot(u.grad, v.grad)

    @BilinearForm
    def film(u, v, w):
        return film_coefficient * u * v

    @LinearForm
    def film_load(v, w):
        return film_coefficient * sink_temperature * v

    basis = Basis(mesh, ElementTetP1())
    matrix = asm(stiffness, basis)
    film_basis = FacetBasis(
        mesh, ElementTetP1(), facets=binding["cold_end"]["solver_facets"],
    )
    matrix += asm(film, film_basis)
    rhs = asm(film_load, film_basis)
    hot_dofs = np.atleast_1d(basis.get_dofs(binding["hot_end"]["solver_facets"]).all())
    require(len(hot_dofs) > 0, "Convection hot boundary is empty")
    prescribed = np.zeros(basis.N)
    prescribed[hot_dofs] = hot_temperature
    condensed_matrix, condensed_rhs, _, interior_dofs = condense(
        matrix, rhs, D=hot_dofs, x=prescribed,
    )
    coefficients = np.zeros(basis.N)
    coefficients[interior_dofs] = solve(condensed_matrix, condensed_rhs)
    coefficients[hot_dofs] = prescribed[hot_dofs]
    require(np.all(np.isfinite(coefficients)), "Convection solution is nonfinite")

    quadrature = Basis(mesh, ElementTetP1(), intorder=5)
    numerical = quadrature.interpolate(coefficients)
    exact = exact_temperature(quadrature.global_coordinates()[0])
    l2_error = float(np.sqrt(np.sum(quadrature.dx * (numerical - exact)**2)))
    heat_flux = element_heat_flux(basis, coefficients, CONDUCTIVITY)
    residual = matrix @ coefficients - rhs
    hot_reaction = float(residual[hot_dofs].sum())
    film_temperature = film_basis.interpolate(coefficients)
    convection_heat_flow = float(
        film_coefficient * np.sum(film_basis.dx * (film_temperature - sink_temperature)),
    )
    analytic_flux = (hot_temperature - sink_temperature) / (
        LENGTH / CONDUCTIVITY + 1.0 / film_coefficient
    )
    analytic_heat_flow = analytic_flux * WIDTH * THICKNESS
    result = {
        "dofs": int(basis.N),
        "temperature_l2_error_k": l2_error,
        "temperature_min_k": float(coefficients.min()),
        "temperature_max_k": float(coefficients.max()),
        "hot_reaction_w": hot_reaction,
        "convection_heat_flow_w": convection_heat_flow,
        "energy_balance_residual_w": float(hot_reaction - convection_heat_flow),
        "analytic_heat_flux_w_per_mm2": float(analytic_flux),
        "analytic_total_heat_flow_w": float(analytic_heat_flow),
        "relative_heat_flow_error": float(abs(hot_reaction - analytic_heat_flow) / analytic_heat_flow),
    }
    return basis, coefficients, heat_flux, result


def _cold_face_map(data):
    tetrahedra = data.cells_dict["tetra"]
    local_faces = ((0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0))
    mapping = {}
    for element_index, tetrahedron in enumerate(tetrahedra):
        for face_number, local_nodes in enumerate(local_faces, start=1):
            key = tuple(sorted(int(tetrahedron[node]) for node in local_nodes))
            mapping.setdefault(key, (element_index + 1, face_number))
    return mapping


def write_convection_heat_input(mesh_path, input_path, *, film_coefficient=FILM_COEFFICIENT,
                                hot_temperature=HOT_TEMPERATURE,
                                sink_temperature=SINK_TEMPERATURE):
    require(math.isfinite(film_coefficient) and film_coefficient > 0,
            "Film coefficient must be finite and positive")
    require(math.isfinite(hot_temperature) and math.isfinite(sink_temperature),
            "Convection temperatures must be finite")
    data = meshio.gmsh.read(mesh_path)
    tetrahedra = data.cells_dict["tetra"]
    require(len(tetrahedra) > 0, "Convection mesh has no tetrahedra")
    _surface_nodes(data, "hot_end")
    cold_nodes = _surface_nodes(data, "cold_end")
    group_id = int(data.field_data["cold_end"][0])
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    cold_triangles = triangles[tags == group_id]
    face_map = _cold_face_map(data)
    film_faces = []
    for triangle in cold_triangles:
        key = tuple(sorted(int(node) for node in triangle))
        require(key in face_map, "Could not map cold boundary triangle to a tetrahedron face")
        film_faces.append(face_map[key])
    require(film_faces, "Convection boundary has no element faces")

    lines = ["*HEADING", "MeshAgent Phase 12 convection boundary", "*NODE, NSET=NALL"]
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
        "*INITIAL CONDITIONS, TYPE=TEMPERATURE",
        "NALL, 0.",
        "*STEP",
        "*HEAT TRANSFER, STEADY STATE",
        "1., 1.",
        "*BOUNDARY",
        f"HOT_END, 11, 11, {_format_float(hot_temperature)}",
        "*FILM",
    ])
    for element, face in film_faces:
        lines.append(
            f"{element}, F{face}, {_format_float(sink_temperature)}, "
            f"{_format_float(film_coefficient)}",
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
        "cold_boundary_nodes": int(len(cold_nodes)),
        "film_face_count": len(film_faces),
        "film_coefficient_w_per_mm2_k": float(film_coefficient),
        "sink_temperature_k": float(sink_temperature),
        "hot_temperature_k": float(hot_temperature),
    }


def validate_convection_heat_input(input_path, *, film_coefficient=FILM_COEFFICIENT,
                                   sink_temperature=SINK_TEMPERATURE):
    lines = Path(input_path).read_text(encoding="utf-8").splitlines()
    upper = [line.strip().upper() for line in lines]
    require("*ELEMENT, TYPE=DC3D4, ELSET=EALL" in upper,
            "Convection input must use DC3D4")
    require("*FILM" in upper, "Convection input is missing FILM")
    film_index = upper.index("*FILM")
    face_count = 0
    for line in lines[film_index + 1:]:
        if line.strip().startswith("*"):
            break
        if line.strip():
            element, label, sink, coefficient = (part.strip() for part in line.split(","))
            require(label.upper().startswith("F") and int(element) > 0,
                    "Invalid convection face record")
            require(math.isclose(float(sink), sink_temperature, rel_tol=1e-12),
                    "Convection sink temperature mismatch")
            require(math.isclose(float(coefficient), film_coefficient, rel_tol=1e-12),
                    "Convection film coefficient mismatch")
            face_count += 1
    require(face_count > 0, "Convection input has no film faces")
    return {"film_face_count": face_count,
            "film_coefficient_w_per_mm2_k": float(film_coefficient),
            "sink_temperature_k": float(sink_temperature)}


def solve_convection_heat(mesh_path, workdir, executable=None, timeout=300, *,
                          film_coefficient=FILM_COEFFICIENT,
                          hot_temperature=HOT_TEMPERATURE,
                          sink_temperature=SINK_TEMPERATURE):
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    input_path = workdir / "job.inp"
    metadata = write_convection_heat_input(
        mesh_path, input_path, film_coefficient=film_coefficient,
        hot_temperature=hot_temperature, sink_temperature=sink_temperature,
    )
    metadata["input_validation"] = validate_convection_heat_input(
        input_path, film_coefficient=film_coefficient, sink_temperature=sink_temperature,
    )
    dat_path, stdout = run_ccx(input_path, workdir, executable, timeout)
    result, temperature, heat_flux = extract_heat_results(mesh_path, dat_path)
    result["mesh_sha256"] = metadata["mesh_sha256"]
    result["tetrahedra"] = metadata["tetrahedra"]
    write_json(workdir / "result.json", {"metadata": metadata, "result": result})
    return result, metadata, stdout, temperature, heat_flux
