"""CalculiX adapter for the Phase 8 static elasticity benchmark."""

import math
import os
from pathlib import Path
import re
import shutil
import subprocess

import meshio
import numpy as np
from skfem.quadrature import get_quadrature_tet

from .static_milestone import (
    BAND, CENTER, E, LENGTH, NU, THICKNESS, TRACTION, WIDTH,
    expected_areas, require, verified_mesh, write_json,
)


def find_ccx(executable=None):
    """Resolve the CalculiX solver without requiring shell activation."""
    candidates = [executable, os.environ.get("MESHAGENT_CCX"), shutil.which("ccx")]
    candidates.extend([
        Path.home() / ".local/bin/ccx",
        Path.home() / ".micromamba/envs/calculix/bin/ccx",
    ])
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return str(Path(candidate).resolve())
    raise FileNotFoundError("CalculiX ccx executable not found; set MESHAGENT_CCX")


def _surface_data(data, name):
    group_id = int(data.field_data[name][0])
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    cells = triangles[tags == group_id]
    require(len(cells) > 0, f"Empty mesh group {name}")
    return cells


def _node_set(data, name):
    return np.unique(_surface_data(data, name).ravel() + 1)


def _triangle_areas(points, triangles):
    vertices = points[triangles]
    return np.linalg.norm(
        np.cross(vertices[:, 1] - vertices[:, 0], vertices[:, 2] - vertices[:, 0]), axis=1,
    ) / 2


def _consistent_load(data):
    triangles = _surface_data(data, "load_end")
    areas = _triangle_areas(data.points, triangles)
    weights = np.zeros(len(data.points))
    np.add.at(weights, triangles.ravel(), np.repeat(areas / 3, 3))
    load = TRACTION * weights
    expected = TRACTION * WIDTH * THICKNESS
    require(math.isclose(float(load.sum()), expected, rel_tol=1e-7),
            f"Incorrect assembled axial force: {load.sum()} != {expected}")
    return load, float(areas.sum())


def _format_float(value):
    text = f"{float(value):.17f}".rstrip("0").rstrip(".")
    return "0" if text in {"-0", ""} else text


def _write_static_input(data, path, radius):
    points = data.points
    tetra = data.cells_dict["tetra"]
    require(len(tetra) > 0, "Mesh has no tetrahedra")
    constraints = {"fixed_end": (1, 3)} if radius else {
        "fixed_end": (1, 1), "y_min": (2, 2), "z_min": (3, 3),
    }
    surfaces = {name: _node_set(data, name) for name in data.field_data if name != "solid"}
    support = np.unique(np.concatenate([surfaces[name] for name in constraints]))
    load, load_area = _consistent_load(data)
    lines = [
        "*HEADING",
        "MeshAgent Phase 8 static elasticity benchmark",
        "*NODE, NSET=NALL",
    ]
    lines.extend(f"{i + 1}, {_format_float(x)}, {_format_float(y)}, {_format_float(z)}"
                 for i, (x, y, z) in enumerate(points))
    lines.extend(["*ELEMENT, TYPE=C3D4, ELSET=EALL"])
    lines.extend(f"{i + 1}, " + ", ".join(str(int(node) + 1) for node in cell)
                 for i, cell in enumerate(tetra))
    def write_set(name, nodes):
        lines.append(f"*NSET, NSET={name.upper()}")
        values = [str(int(node)) for node in nodes]
        lines.extend(", ".join(values[i:i + 16]) for i in range(0, len(values), 16))

    for name, nodes in surfaces.items():
        write_set(name, nodes)
    write_set("SUPPORT", support)
    lines.extend([
        "*MATERIAL, NAME=STEEL",
        "*ELASTIC",
        f"{_format_float(E)}, {_format_float(NU)}",
        "*SOLID SECTION, ELSET=EALL, MATERIAL=STEEL",
        "*BOUNDARY",
    ])
    for name, (first, last) in constraints.items():
        lines.append(f"{name.upper()}, {first}, {last}")
    lines.append("*STEP")
    lines.append("*STATIC")
    lines.append("*CLOAD")
    for node, force in enumerate(load, start=1):
        if abs(force) > 1e-14:
            lines.append(f"{node}, 1, {_format_float(force)}")
    lines.extend([
        "*NODE PRINT, NSET=NALL",
        "U",
        "*NODE PRINT, NSET=SUPPORT",
        "RF",
        "*EL PRINT, ELSET=EALL",
        "S",
        "*END STEP",
    ])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"constraints": constraints, "support_nodes": support.tolist(),
            "applied_force_n": float(load.sum()), "load_area_mm2": load_area}


def validate_static_input(input_path, radius):
    """Validate units, sets, constraints, loads and output requests in a deck."""
    lines = Path(input_path).read_text(encoding="utf-8").splitlines()
    upper = [line.strip().upper() for line in lines]
    require("*NODE, NSET=NALL" in upper, "CalculiX input has no NALL node set")
    require("*ELEMENT, TYPE=C3D4, ELSET=EALL" in upper,
            "CalculiX input has no C3D4 element set")

    node_sets = {}
    current = None
    for line in upper:
        if line.startswith("*NSET"):
            match = re.search(r"NSET=([^,\s]+)", line)
            require(match is not None, "CalculiX input has an unnamed node set")
            current = match.group(1)
            node_sets[current] = []
        elif line.startswith("*"):
            current = None
        elif current:
            node_sets[current].extend(int(value) for value in line.split(","))
    required_sets = {name.upper() for name in expected_areas(radius)} | {"SUPPORT"}
    for name in sorted(required_sets):
        require(node_sets.get(name), f"Empty CalculiX node set: {name}")

    elastic_index = upper.index("*ELASTIC")
    elastic = [float(value) for value in lines[elastic_index + 1].split(",")]
    require(len(elastic) == 2 and math.isclose(elastic[0], E, rel_tol=1e-12)
            and math.isclose(elastic[1], NU, rel_tol=1e-12),
            "CalculiX unit/material mismatch: expected N-mm-MPa steel")

    cload_index = upper.index("*CLOAD")
    total_load = 0.0
    for line in lines[cload_index + 1:]:
        if line.strip().startswith("*"):
            break
        if not line.strip():
            continue
        node, dof, value = (float(part) for part in line.split(","))
        if int(dof) == 1:
            total_load += value
    expected_load = TRACTION * WIDTH * THICKNESS
    require(math.isclose(total_load, expected_load, rel_tol=1e-7),
            f"CalculiX unit/load mismatch: {total_load} != {expected_load}")

    expected_constraints = {"FIXED_END": (1, 3)} if radius else {
        "FIXED_END": (1, 1), "Y_MIN": (2, 2), "Z_MIN": (3, 3),
    }
    boundary_index = upper.index("*BOUNDARY")
    constraints = {}
    for line in lines[boundary_index + 1:]:
        if line.strip().startswith("*"):
            break
        if not line.strip():
            continue
        name, first, last = (part.strip().upper() for part in line.split(","))
        constraints[name] = (int(first), int(last))
    require(constraints == expected_constraints,
            f"CalculiX underconstraint or invalid boundary mapping: {constraints}")

    def has_output(card, value):
        return any(upper[i] == card and i + 1 < len(upper) and upper[i + 1] == value
                   for i in range(len(upper) - 1))

    require(has_output("*NODE PRINT, NSET=NALL", "U"),
            "CalculiX input is missing the displacement output request")
    require(has_output("*NODE PRINT, NSET=SUPPORT", "RF"),
            "CalculiX input is missing the reaction-force output request")
    require(has_output("*EL PRINT, ELSET=EALL", "S"),
            "CalculiX input is missing the stress output request")
    return {
        "node_set_counts": {name: len(node_sets[name]) for name in sorted(required_sets)},
        "youngs_modulus_mpa": elastic[0], "poisson_ratio": elastic[1],
        "applied_force_n": total_load, "constraints": constraints,
    }


def validate_solver_log(stdout, stderr=""):
    """Reject solver warnings and errors before any result is accepted."""
    combined = f"{stdout}\n{stderr}"
    match = re.search(r"(?im)^\s*\*?\s*(WARNING|ERROR)\b[^\n]*", combined)
    if match is not None:
        raise ValueError(f"CalculiX solver warning/error: {match.group(0).strip()}")


_PARSE_DAT_CACHE = {}


def parse_dat(path):
    """Parse the displacement, reaction-force and stress tables from ccx output.

    Results are memoized by (resolved path, size, mtime_ns): adaptive-loop
    workers parse the same .dat twice (solver extraction + indicator/target
    extraction), and the returned tables are treated as read-only by all
    callers. A rewritten file invalidates the entry via its stat key.
    """
    resolved = Path(path).resolve()
    stat = resolved.stat()
    key = (str(resolved), stat.st_size, stat.st_mtime_ns)
    if key in _PARSE_DAT_CACHE:
        return _PARSE_DAT_CACHE[key]
    sections = _parse_dat_uncached(resolved)
    if len(_PARSE_DAT_CACHE) >= 8:
        _PARSE_DAT_CACHE.pop(next(iter(_PARSE_DAT_CACHE)))
    _PARSE_DAT_CACHE[key] = sections
    return sections


def _parse_dat_uncached(path):
    sections = {"displacements": {}, "forces": {}, "stresses": {}}
    current = None
    for raw in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        lower = line.lower()
        if lower.startswith("displacements "):
            current = "displacements"
            continue
        if lower.startswith("forces "):
            current = "forces"
            continue
        if lower.startswith("stresses "):
            current = "stresses"
            continue
        if not line or current is None:
            continue
        parts = line.replace("D", "E").split()
        try:
            values = [float(part) for part in parts]
        except ValueError:
            current = None
            continue
        if current == "stresses" and len(values) == 8:
            element = int(values[0])
            sections[current].setdefault(element, []).append(np.array(values[2:]))
        elif current in {"displacements", "forces"} and len(values) == 4:
            sections[current][int(values[0])] = np.array(values[1:])
        else:
            current = None
    require(sections["displacements"], "CalculiX output has no displacement table")
    require(sections["forces"], "CalculiX output has no reaction-force table")
    require(sections["stresses"], "CalculiX output has no stress table")
    return sections


def run_ccx(input_path, workdir, executable=None, timeout=300):
    """Run CalculiX in an isolated working directory and validate completion."""
    executable = find_ccx(executable)
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({"OMP_NUM_THREADS": "1", "CCX_NPROC_EQUATION_SOLVER": "1",
                "CCX_NPROC_FIELD": "1"})
    try:
        completed = subprocess.run(
            [executable, Path(input_path).stem], cwd=workdir, env=env,
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        stdout = error.stdout or ""
        stderr = error.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        (workdir / "stdout.log").write_text(stdout, encoding="utf-8")
        (workdir / "stderr.log").write_text(stderr, encoding="utf-8")
        raise TimeoutError(f"CalculiX exceeded {timeout} seconds") from error
    (workdir / "stdout.log").write_text(completed.stdout, encoding="utf-8")
    (workdir / "stderr.log").write_text(completed.stderr, encoding="utf-8")
    validate_solver_log(completed.stdout, completed.stderr)
    dat_path = workdir / f"{Path(input_path).stem}.dat"
    require(completed.returncode == 0, f"CalculiX exited with code {completed.returncode}")
    require("Job finished" in completed.stdout, "CalculiX did not report Job finished")
    require(dat_path.is_file() and dat_path.stat().st_size > 0,
            "CalculiX did not produce a nonempty .dat file")
    return dat_path, completed.stdout


def _annulus_stress(data, radius, stress_by_element):
    tetra = data.cells_dict["tetra"]
    vertices = data.points[tetra]
    jacobian = (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1)
    determinant = np.linalg.det(jacobian)
    require(np.all(np.isfinite(determinant) & (determinant > 0)),
            "CalculiX mesh has invalid tetrahedra")
    xi, quadrature_weights = get_quadrature_tet(5)
    barycentric = np.vstack((1 - xi.sum(axis=0), xi))
    locations = vertices.transpose(0, 2, 1) @ barycentric
    distance = np.hypot(locations[:, 0] - CENTER[0], locations[:, 1] - CENTER[1])
    in_annulus = (distance >= radius) & (distance <= radius + BAND)
    volume = determinant * (in_annulus @ quadrature_weights)
    stress = np.array([np.mean([row[0] for row in stress_by_element[i + 1]])
                       for i in range(len(tetra))])
    total_volume = float(volume.sum())
    require(total_volume > 0, "Annulus integration volume is empty")
    return float(stress @ volume / total_volume), total_volume


def extract_results(mesh_path, radius, dat_path):
    data = meshio.gmsh.read(mesh_path)
    tables = parse_dat(dat_path)
    node_count = len(data.points)
    require(set(tables["displacements"]) == set(range(1, node_count + 1)),
            "CalculiX displacement table does not cover every mesh node")
    displacement = np.array([tables["displacements"][i] for i in range(1, node_count + 1)])
    require(np.all(np.isfinite(displacement)), "CalculiX returned nonfinite displacements")
    load, load_area = _consistent_load(data)
    weights = load / TRACTION
    reaction = np.zeros_like(displacement)
    constrained = np.zeros_like(displacement, dtype=bool)
    if radius:
        nodes = _node_set(data, "fixed_end") - 1
        constrained[nodes, :] = True
    else:
        for name, component in (("fixed_end", 0), ("y_min", 1), ("z_min", 2)):
            nodes = _node_set(data, name) - 1
            constrained[nodes, component] = True
    for node, force in tables["forces"].items():
        reaction[node - 1, constrained[node - 1]] = force[constrained[node - 1]]
    applied = np.zeros_like(displacement)
    applied[:, 0] = load
    force_error = np.linalg.norm((applied + reaction).sum(axis=0)) / float(load.sum())
    applied_moment = np.cross(data.points, applied).sum(axis=0)
    reaction_moment = np.cross(data.points, reaction).sum(axis=0)
    moment_error = np.linalg.norm(applied_moment + reaction_moment)
    moment_error /= float(load.sum()) * LENGTH
    require(force_error < 1e-6 and moment_error < 1e-6,
            f"CalculiX force/moment balance failed: {force_error}, {moment_error}")
    result = {
        "solver": "CalculiX C3D4",
        "dofs": node_count * 3,
        "applied_force_n": float(load.sum()),
        "reaction_force_n": reaction.sum(axis=0).tolist(),
        "relative_force_residual": float(force_error),
        "relative_moment_residual": float(moment_error),
        "end_mean_ux_mm": float(weights @ displacement[:, 0] / weights.sum()),
        "load_area_mm2": load_area,
    }
    if radius:
        stress, volume = _annulus_stress(data, radius, tables["stresses"])
        result.update(annulus_mean_sigma_xx_mpa=stress, annulus_integrated_volume_mm3=volume)
    else:
        exact = TRACTION * LENGTH / E
        error = abs(result["end_mean_ux_mm"] - exact) / exact
        require(error <= 0.01, f"CalculiX bar analytic displacement failed: {error:.3g}")
        result.update(analytic_end_ux_mm=exact, relative_analytic_error=error)
    return result


def write_static_input(mesh_path, input_path, radius):
    """Validate an archived mesh and write a CalculiX static-analysis deck."""
    _, _, audit = verified_mesh(mesh_path, radius)
    data = meshio.gmsh.read(mesh_path)
    metadata = _write_static_input(data, input_path, radius)
    metadata["input_validation"] = validate_static_input(input_path, radius)
    metadata["mesh_sha256"] = audit["mesh_sha256"]
    metadata["tetrahedra"] = audit["metrics"]["tetrahedra"]
    return metadata


def solve_static(mesh_path, radius, workdir, executable=None, timeout=300):
    """Solve one archived Phase 8 mesh with CalculiX and extract target quantities."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    input_path = workdir / "job.inp"
    metadata = write_static_input(mesh_path, input_path, radius)
    dat_path, stdout = run_ccx(input_path, workdir, executable, timeout)
    result = extract_results(mesh_path, radius, dat_path)
    result["mesh_sha256"] = metadata["mesh_sha256"]
    result["tetrahedra"] = metadata["tetrahedra"]
    write_json(workdir / "result.json", {"metadata": metadata, "result": result})
    return result, metadata, stdout
