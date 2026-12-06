"""CalculiX steady-state heat-transfer adapter for Phase 12 WP2."""

import math
from pathlib import Path

import meshio
import numpy as np

from .calculix import _format_float, find_ccx, run_ccx
from .conduction import CONDUCTIVITY, LENGTH, T_COLD, T_HOT
from .static_milestone import digest, require, write_json


def _surface_nodes(data, name):
    require(name in data.field_data, f"Missing thermal physical group {name}")
    group_id = int(data.field_data[name][0])
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    nodes = np.unique(triangles[tags == group_id].ravel() + 1)
    require(len(nodes) > 0, f"Empty thermal node set {name}")
    return nodes


def write_heat_input(mesh_path, input_path, *, conductivity=CONDUCTIVITY,
                     hot_temperature=T_HOT, cold_temperature=T_COLD):
    require(math.isfinite(conductivity) and conductivity > 0,
            "Thermal conductivity must be finite and positive")
    require(math.isfinite(hot_temperature) and math.isfinite(cold_temperature),
            "Boundary temperatures must be finite")
    require(hot_temperature != cold_temperature, "Hot and cold temperatures must differ")
    data = meshio.gmsh.read(mesh_path)
    tetrahedra = data.cells_dict["tetra"]
    require(len(tetrahedra) > 0, "Heat-transfer mesh has no tetrahedra")
    require("hot_end" in data.field_data and "cold_end" in data.field_data,
            "Heat-transfer mesh is missing hot_end or cold_end physical group")
    _surface_nodes(data, "hot_end")
    _surface_nodes(data, "cold_end")
    lines = ["*HEADING", "MeshAgent Phase 12 steady conduction", "*NODE, NSET=NALL"]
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
        _format_float(conductivity),
        "*SOLID SECTION, ELSET=EALL, MATERIAL=STEEL",
        "*INITIAL CONDITIONS, TYPE=TEMPERATURE",
        "NALL, 0.",
        "*STEP",
        "*HEAT TRANSFER, STEADY STATE",
        "1., 1.",
        "*BOUNDARY",
        f"HOT_END, 11, 11, {_format_float(hot_temperature)}",
        f"COLD_END, 11, 11, {_format_float(cold_temperature)}",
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
        "conductivity_w_per_mm_k": float(conductivity),
        "hot_temperature_k": float(hot_temperature),
        "cold_temperature_k": float(cold_temperature),
        "element_type": "DC3D4",
        "temperature_dof": 11,
    }


def validate_heat_input(input_path, *, conductivity=CONDUCTIVITY,
                        hot_temperature=T_HOT, cold_temperature=T_COLD):
    lines = Path(input_path).read_text(encoding="utf-8").splitlines()
    upper = [line.strip().upper() for line in lines]
    require("*ELEMENT, TYPE=DC3D4, ELSET=EALL" in upper,
            "Heat-transfer input must use DC3D4 elements")
    require("*CONDUCTIVITY" in upper, "Heat-transfer input is missing conductivity")
    require("*INITIAL CONDITIONS, TYPE=TEMPERATURE" in upper,
            "Heat-transfer input is missing initial temperature")
    require("*HEAT TRANSFER, STEADY STATE" in upper,
            "Heat-transfer input is missing steady-state procedure")
    conductivity_index = upper.index("*CONDUCTIVITY")
    actual_conductivity = float(lines[conductivity_index + 1].split(",")[0])
    require(math.isclose(actual_conductivity, conductivity, rel_tol=1e-12),
            "Heat-transfer conductivity mismatch")
    boundary_index = upper.index("*BOUNDARY")
    boundary = {}
    for line in lines[boundary_index + 1:]:
        if line.strip().startswith("*"):
            break
        if line.strip():
            name, first, last, value = (part.strip() for part in line.split(","))
            boundary[name.upper()] = (int(first), int(last), float(value))
    require(boundary == {
        "HOT_END": (11, 11, float(hot_temperature)),
        "COLD_END": (11, 11, float(cold_temperature)),
    }, "Heat-transfer temperature boundary mismatch")
    require(any(upper[index] == "*NODE PRINT, NSET=NALL" and upper[index + 1] == "NT"
                for index in range(len(upper) - 1)),
            "Heat-transfer input is missing NT output")
    require(any(upper[index] == "*EL PRINT, ELSET=EALL" and upper[index + 1] == "HFL"
                for index in range(len(upper) - 1)),
            "Heat-transfer input is missing HFL output")
    return {"conductivity_w_per_mm_k": actual_conductivity, "boundary": boundary}


def parse_heat_dat(path):
    temperatures = {}
    heat_flux = {}
    current = None
    for raw in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        lower = line.lower()
        if lower.startswith("temperatures "):
            current = "temperatures"
            continue
        if lower.startswith("heat flux "):
            current = "heat_flux"
            continue
        if not line or current is None:
            continue
        parts = line.replace("D", "E").split()
        try:
            values = [float(part) for part in parts]
        except ValueError:
            current = None
            continue
        if current == "temperatures" and len(values) == 2:
            temperatures[int(values[0])] = values[1]
        elif current == "heat_flux" and len(values) == 5:
            heat_flux.setdefault(int(values[0]), []).append(np.array(values[2:]))
        else:
            current = None
    require(temperatures, "CalculiX output has no temperature table")
    require(heat_flux, "CalculiX output has no heat-flux table")
    return {"temperatures": temperatures, "heat_flux": heat_flux}


def extract_heat_results(mesh_path, dat_path):
    data = meshio.gmsh.read(mesh_path)
    tables = parse_heat_dat(dat_path)
    node_count = len(data.points)
    require(set(tables["temperatures"]) == set(range(1, node_count + 1)),
            "CalculiX temperature table does not cover every node")
    temperature = np.array([tables["temperatures"][index]
                            for index in range(1, node_count + 1)])
    tetrahedra = data.cells_dict["tetra"]
    require(set(tables["heat_flux"]) == set(range(1, len(tetrahedra) + 1)),
            "CalculiX heat-flux table does not cover every tetrahedron")
    heat_flux = np.array([
        np.mean(tables["heat_flux"][index + 1], axis=0)
        for index in range(len(tetrahedra))
    ])
    vertices = data.points[tetrahedra]
    determinant = np.linalg.det(
        (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1),
    )
    require(np.all(np.isfinite(determinant) & (determinant > 0)),
            "CalculiX heat-transfer mesh has invalid tetrahedra")
    volume = determinant / 6.0
    mean_flux_x = float(np.sum(volume * heat_flux[:, 0]) / np.sum(volume))
    total_heat_flow = float(mean_flux_x * np.sum(volume) / LENGTH)
    result = {
        "solver": "CalculiX DC3D4",
        "dofs": int(node_count),
        "temperature_min_k": float(temperature.min()),
        "temperature_max_k": float(temperature.max()),
        "mean_heat_flux_x_w_per_mm2": mean_flux_x,
        "total_heat_flow_w": total_heat_flow,
    }
    return result, temperature, heat_flux


def solve_heat(mesh_path, workdir, executable=None, timeout=300, *,
               conductivity=CONDUCTIVITY, hot_temperature=T_HOT,
               cold_temperature=T_COLD):
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    input_path = workdir / "job.inp"
    metadata = write_heat_input(
        mesh_path, input_path, conductivity=conductivity,
        hot_temperature=hot_temperature, cold_temperature=cold_temperature,
    )
    metadata["input_validation"] = validate_heat_input(
        input_path, conductivity=conductivity,
        hot_temperature=hot_temperature, cold_temperature=cold_temperature,
    )
    dat_path, stdout = run_ccx(input_path, workdir, executable, timeout)
    result, temperature, heat_flux = extract_heat_results(mesh_path, dat_path)
    result["mesh_sha256"] = metadata["mesh_sha256"]
    result["tetrahedra"] = metadata["tetrahedra"]
    write_json(workdir / "result.json", {"metadata": metadata, "result": result})
    return result, metadata, stdout, temperature, heat_flux


def compare_heat_fields(scikit_temperature, scikit_heat_flux,
                        calculix_temperature, calculix_heat_flux):
    scikit_temperature = np.asarray(scikit_temperature, dtype=float)
    calculix_temperature = np.asarray(calculix_temperature, dtype=float)
    scikit_heat_flux = np.asarray(scikit_heat_flux, dtype=float)
    calculix_heat_flux = np.asarray(calculix_heat_flux, dtype=float)
    require(scikit_temperature.shape == calculix_temperature.shape,
            "Temperature field shape mismatch")
    require(scikit_heat_flux.shape == calculix_heat_flux.shape,
            "Heat-flux field shape mismatch")
    temperature_difference = float(np.max(np.abs(scikit_temperature - calculix_temperature)))
    scikit_norm = np.linalg.norm(scikit_heat_flux, axis=1)
    calculix_norm = np.linalg.norm(calculix_heat_flux, axis=1)
    relative = np.linalg.norm(scikit_heat_flux - calculix_heat_flux, axis=1) / np.maximum(
        scikit_norm, 1e-12,
    )
    return {
        "temperature_max_abs_difference_k": temperature_difference,
        "heat_flux_max_relative_difference": float(relative.max()),
        "heat_flux_scikit_max_norm": float(scikit_norm.max()),
        "heat_flux_calculix_max_norm": float(calculix_norm.max()),
    }


def write_manufactured_heat_input(mesh_path, input_path, *, body_flux=None):
    from .conduction_manufactured import BODY_FLUX, exact_temperature

    if body_flux is None:
        body_flux = BODY_FLUX
    require(math.isfinite(body_flux) and body_flux > 0, "Body flux must be positive")
    data = meshio.gmsh.read(mesh_path)
    tetrahedra = data.cells_dict["tetra"]
    require(len(tetrahedra) > 0, "Manufactured heat-transfer mesh has no tetrahedra")
    boundary_nodes = set()
    for name in data.field_data:
        if name != "solid":
            boundary_nodes.update(int(node) for node in _surface_nodes(data, name))
    require(boundary_nodes, "Manufactured heat-transfer mesh has no boundary nodes")
    lines = ["*HEADING", "MeshAgent Phase 12 manufactured conduction", "*NODE, NSET=NALL"]
    lines.extend(
        f"{index + 1}, " + ", ".join(_format_float(value) for value in point)
        for index, point in enumerate(data.points)
    )
    lines.append("*ELEMENT, TYPE=DC3D4, ELSET=EALL")
    lines.extend(
        f"{index + 1}, " + ", ".join(str(int(node) + 1) for node in cell)
        for index, cell in enumerate(tetrahedra)
    )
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
        "*DFLUX",
        f"EALL, BF, {_format_float(body_flux)}",
        "*BOUNDARY",
    ])
    for node in sorted(boundary_nodes):
        temperature = float(exact_temperature(data.points[node - 1]))
        lines.append(f"{node}, 11, 11, {_format_float(temperature)}")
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
        "boundary_nodes": len(boundary_nodes),
        "conductivity_w_per_mm_k": float(CONDUCTIVITY),
        "body_flux_w_per_mm3": float(body_flux),
        "element_type": "DC3D4",
        "temperature_dof": 11,
    }


def validate_manufactured_heat_input(input_path, *, body_flux=None):
    from .conduction_manufactured import BODY_FLUX

    if body_flux is None:
        body_flux = BODY_FLUX
    lines = Path(input_path).read_text(encoding="utf-8").splitlines()
    upper = [line.strip().upper() for line in lines]
    require("*ELEMENT, TYPE=DC3D4, ELSET=EALL" in upper,
            "Manufactured input must use DC3D4")
    require("*DFLUX" in upper, "Manufactured input is missing body flux")
    dflux_index = upper.index("*DFLUX")
    parts = [part.strip() for part in lines[dflux_index + 1].split(",")]
    require(len(parts) == 3 and parts[0].upper() == "EALL" and parts[1].upper() == "BF",
            "Manufactured input must apply BF to EALL")
    actual_flux = float(parts[2])
    require(math.isclose(actual_flux, body_flux, rel_tol=1e-12),
            "Manufactured body flux mismatch")
    boundary_index = upper.index("*BOUNDARY")
    boundary_count = 0
    for line in lines[boundary_index + 1:]:
        if line.strip().startswith("*"):
            break
        if line.strip():
            node, first, last, value = (part.strip() for part in line.split(","))
            require(int(first) == 11 and int(last) == 11,
                    "Manufactured temperature boundary must use DOF 11")
            require(math.isfinite(float(value)), "Manufactured boundary temperature is nonfinite")
            boundary_count += 1
    require(boundary_count > 0, "Manufactured input has no temperature boundary")
    require(any(upper[index] == "*NODE PRINT, NSET=NALL" and upper[index + 1] == "NT"
                for index in range(len(upper) - 1)),
            "Manufactured input is missing NT output")
    require(any(upper[index] == "*EL PRINT, ELSET=EALL" and upper[index + 1] == "HFL"
                for index in range(len(upper) - 1)),
            "Manufactured input is missing HFL output")
    return {"body_flux_w_per_mm3": actual_flux, "boundary_node_count": boundary_count}


def solve_manufactured_heat(mesh_path, workdir, executable=None, timeout=300, *,
                            body_flux=None):
    from .conduction_manufactured import BODY_FLUX

    if body_flux is None:
        body_flux = BODY_FLUX
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    input_path = workdir / "job.inp"
    metadata = write_manufactured_heat_input(
        mesh_path, input_path, body_flux=body_flux,
    )
    metadata["input_validation"] = validate_manufactured_heat_input(
        input_path, body_flux=body_flux,
    )
    dat_path, stdout = run_ccx(input_path, workdir, executable, timeout)
    result, temperature, heat_flux = extract_heat_results(mesh_path, dat_path)
    result["mesh_sha256"] = metadata["mesh_sha256"]
    result["tetrahedra"] = metadata["tetrahedra"]
    write_json(workdir / "result.json", {"metadata": metadata, "result": result})
    return result, metadata, stdout, temperature, heat_flux
