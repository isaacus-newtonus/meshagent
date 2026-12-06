"""Three-dimensional steady conduction benchmark for Phase 12 WP1."""

import argparse
import json
import math
from pathlib import Path
import platform
import time

import gmsh
import meshio
import numpy as np
import skfem
from skfem import Basis, BilinearForm, ElementTetP1, asm, condense, solve
from skfem.helpers import dot

from ..config import MeshSettings
from ..step_evaluator import evaluate_step_mesh
from ..step_mesher import configure_mesh
from .phase11_reference import digest, write_json, write_sha256sums
from .static_milestone import (
    BAND, CENTER, GEOMETRY_TOL, LENGTH, THICKNESS, WIDTH, bind_cad, export_step,
    load_step, require,
)

CONDUCTIVITY = 0.045
T_HOT = 100.0
T_COLD = 0.0
LEVELS_MM = (2.5, 1.5)
BOUNDARIES = ("hot_end", "cold_end", "y_min", "y_max", "z_min", "z_max")
PLANES = {
    "hot_end": (0, 0.0), "cold_end": (0, LENGTH),
    "y_min": (1, 0.0), "y_max": (1, WIDTH),
    "z_min": (2, 0.0), "z_max": (2, THICKNESS),
}


def generate_mesh(step, path, size):
    solid, surfaces = load_step(step)
    cad_binding = bind_cad(solid, surfaces, 0.0)
    name_map = {
        "fixed_end": "hot_end", "load_end": "cold_end",
        "y_min": "y_min", "y_max": "y_max", "z_min": "z_min", "z_max": "z_max",
    }
    groups = {name_map[name]: [face["tag"]] for name, face in cad_binding.items()}
    gmsh.model.addPhysicalGroup(3, [solid], name="solid")
    for name, tags in groups.items():
        gmsh.model.addPhysicalGroup(2, tags, name=name)
    options = {
        "General.NumThreads": 1,
        "Mesh.Algorithm3D": 1,
        "Mesh.ElementOrder": 1,
        "Mesh.RecombineAll": 0,
        "Mesh.MeshSizeMin": size,
        "Mesh.MeshSizeMax": size,
        "Mesh.MeshSizeFromPoints": 0,
        "Mesh.MeshSizeFromCurvature": 0,
        "Mesh.MeshSizeExtendFromBoundary": 0,
        "Mesh.Optimize": 1,
        "Mesh.MshFileVersion": 4.1,
        "Mesh.Binary": 1,
    }
    for option, value in options.items():
        gmsh.option.setNumber(option, value)
    gmsh.model.mesh.generate(3)
    gmsh.write(str(path))
    gmsh.model.remove()
    return cad_binding


def verify_mesh(path):
    audit = evaluate_step_mesh(path, boundary_groups=BOUNDARIES)
    require(audit["status"] == "passed", "; ".join(audit["failures"]))
    data = meshio.gmsh.read(path)
    mesh = skfem.MeshTet(
        np.ascontiguousarray(data.points.T),
        np.ascontiguousarray(data.cells_dict["tetra"].T),
    )
    faces = mesh.facets.T
    exterior = {tuple(faces[index]): index for index in mesh.boundary_facets()}
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    binding = {}
    for name in BOUNDARIES:
        group_id = int(data.field_data[name][0])
        cells = triangles[tags == group_id]
        require(len(cells) > 0, f"Empty conduction mesh group {name}")
        points = data.points[cells]
        axis, coordinate = PLANES[name]
        error = float(np.max(np.abs(points[:, :, axis] - coordinate)))
        require(error < GEOMETRY_TOL, f"Conduction mesh group on the wrong geometry: {name}")
        area = float(np.linalg.norm(
            np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]), axis=1,
        ).sum() / 2.0)
        expected = WIDTH * THICKNESS if axis == 0 else LENGTH * THICKNESS
        if axis == 2:
            expected = LENGTH * WIDTH
        require(math.isclose(area, expected, rel_tol=1e-7),
                f"Conduction mesh area mismatch for {name}")
        facet_ids = np.array(sorted(exterior[tuple(sorted(cell))] for cell in cells))
        binding[name] = {
            "physical_group": group_id,
            "solver_facets": facet_ids.tolist(),
            "mesh_area_mm2": area,
            "max_vertex_offset_mm": error,
        }
    return mesh, binding, audit


PERFORATED_BOUNDARIES = BOUNDARIES + ("bore",)


def generate_perforated_mesh(step, path, radius, size):
    solid, surfaces = load_step(step)
    cad_binding = bind_cad(solid, surfaces, radius)
    name_map = {
        "fixed_end": "hot_end", "load_end": "cold_end",
        "y_min": "y_min", "y_max": "y_max", "z_min": "z_min", "z_max": "z_max",
        "bore": "bore",
    }
    groups = {name_map[name]: [face["tag"]] for name, face in cad_binding.items()}
    gmsh.model.addPhysicalGroup(3, [solid], name="solid")
    for name, tags in groups.items():
        gmsh.model.addPhysicalGroup(2, tags, name=name)
    configure_mesh(
        MeshSettings(global_size_mm=size, local_size_mm=size * 0.52,
                     transition_distance_mm=BAND),
        solid, groups["bore"], (), boundary_groups=groups,
    )
    gmsh.option.setNumber("Mesh.Binary", 1)
    gmsh.model.mesh.generate(3)
    gmsh.write(str(path))
    gmsh.model.remove()
    return cad_binding


def verify_perforated_mesh(path, radius):
    audit = evaluate_step_mesh(path, boundary_groups=PERFORATED_BOUNDARIES)
    require(audit["status"] == "passed", "; ".join(audit["failures"]))
    data = meshio.gmsh.read(path)
    mesh = skfem.MeshTet(
        np.ascontiguousarray(data.points.T),
        np.ascontiguousarray(data.cells_dict["tetra"].T),
    )
    faces = mesh.facets.T
    exterior = {tuple(faces[index]): index for index in mesh.boundary_facets()}
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    cap_area = LENGTH * WIDTH - math.pi * radius**2
    expected_areas = {
        "hot_end": WIDTH * THICKNESS, "cold_end": WIDTH * THICKNESS,
        "y_min": LENGTH * THICKNESS, "y_max": LENGTH * THICKNESS,
        "z_min": cap_area, "z_max": cap_area,
        "bore": 2 * math.pi * radius * THICKNESS,
    }
    binding = {}
    for name in PERFORATED_BOUNDARIES:
        group_id = int(data.field_data[name][0])
        cells = triangles[tags == group_id]
        require(len(cells) > 0, f"Empty conduction mesh group {name}")
        points = data.points[cells]
        if name == "bore":
            error = float(np.max(np.abs(
                np.linalg.norm(points[:, :, :2] - CENTER, axis=2) - radius,
            )))
        else:
            axis, coordinate = PLANES[name]
            error = float(np.max(np.abs(points[:, :, axis] - coordinate)))
        require(error < GEOMETRY_TOL, f"Conduction mesh group on the wrong geometry: {name}")
        area = float(np.linalg.norm(
            np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]), axis=1,
        ).sum() / 2.0)
        require(math.isclose(area, expected_areas[name], rel_tol=0.025 if name in {"bore", "z_min", "z_max"} else 1e-7),
                f"Conduction mesh area mismatch for {name}")
        facet_ids = np.array(sorted(exterior[tuple(sorted(cell))] for cell in cells))
        binding[name] = {
            "physical_group": group_id,
            "solver_facets": facet_ids.tolist(),
            "mesh_area_mm2": area,
            "max_vertex_offset_mm": error,
        }
    return mesh, binding, audit


def element_heat_flux(basis, coefficients, conductivity):
    gradient = basis.interpolate(coefficients).grad
    return -conductivity * gradient[:, :, 0].T


def solve_conduction(mesh, binding, conductivity=CONDUCTIVITY,
                     hot_temperature=T_HOT, cold_temperature=T_COLD,
                     analytic_bar=True):
    require(math.isfinite(conductivity) and conductivity > 0,
            "Thermal conductivity must be finite and positive")
    require(math.isfinite(hot_temperature) and math.isfinite(cold_temperature),
            "Boundary temperatures must be finite")

    @BilinearForm
    def stiffness(u, v, w):
        return conductivity * dot(u.grad, v.grad)

    basis = Basis(mesh, ElementTetP1())
    matrix = asm(stiffness, basis)
    hot_dofs = np.atleast_1d(basis.get_dofs(binding["hot_end"]["solver_facets"]).all())
    cold_dofs = np.atleast_1d(basis.get_dofs(binding["cold_end"]["solver_facets"]).all())
    require(len(hot_dofs) > 0 and len(cold_dofs) > 0,
            "Conduction Dirichlet boundaries are empty")
    prescribed_dofs = np.unique(np.concatenate((hot_dofs, cold_dofs)))
    prescribed = np.zeros(basis.N)
    prescribed[hot_dofs] = hot_temperature
    prescribed[cold_dofs] = cold_temperature
    condensed_matrix, condensed_rhs, _, interior_dofs = condense(
        matrix, np.zeros(basis.N), D=prescribed_dofs, x=prescribed,
    )
    coefficients = np.zeros(basis.N)
    coefficients[interior_dofs] = solve(condensed_matrix, condensed_rhs)
    coefficients[prescribed_dofs] = prescribed[prescribed_dofs]
    require(np.all(np.isfinite(coefficients)), "Conduction solution is nonfinite")

    gradient = basis.interpolate(coefficients).grad
    cell_volumes = basis.dx.sum(axis=1)
    total_volume = float(cell_volumes.sum())
    mean_gradient_x = float(np.sum(cell_volumes * gradient[0, :, 0]) / total_volume)
    heat_flux = float(-conductivity * mean_gradient_x)
    total_heat_flow = float(heat_flux * total_volume / LENGTH)

    residual = matrix @ coefficients
    hot_reaction = float(residual[hot_dofs].sum())
    cold_reaction = float(residual[cold_dofs].sum())
    if analytic_bar:
        quadrature = Basis(mesh, ElementTetP1(), intorder=5)
        coordinates = quadrature.global_coordinates()
        numerical = quadrature.interpolate(coefficients)
        exact = hot_temperature + (cold_temperature - hot_temperature) * coordinates[0] / LENGTH
        l2_error = float(np.sqrt(np.sum(quadrature.dx * (numerical - exact)**2)))
        max_error = float(np.max(np.abs(numerical - exact)))
        exact_flux = conductivity * (hot_temperature - cold_temperature) / LENGTH
        exact_heat_flow = exact_flux * WIDTH * THICKNESS
        relative_error = float(abs(total_heat_flow - exact_heat_flow) / abs(exact_heat_flow))
    else:
        l2_error = None
        max_error = None
        exact_flux = None
        exact_heat_flow = None
        relative_error = None
    result = {
        "dofs": int(basis.N),
        "temperature_min_k": float(coefficients.min()),
        "temperature_max_k": float(coefficients.max()),
        "temperature_l2_error_k": l2_error,
        "temperature_max_error_k": max_error,
        "mean_dT_dx_k_per_mm": mean_gradient_x,
        "heat_flux_x_w_per_mm2": heat_flux,
        "total_heat_flow_w": total_heat_flow,
        "hot_reaction_w": hot_reaction,
        "cold_reaction_w": cold_reaction,
        "energy_balance_residual_w": float(hot_reaction + cold_reaction),
        "analytic_heat_flux_w_per_mm2": float(exact_flux) if exact_flux is not None else None,
        "analytic_total_heat_flow_w": float(exact_heat_flow) if exact_heat_flow is not None else None,
        "relative_heat_flow_error": relative_error,
    }
    return basis, coefficients, result


def run(output):
    output = Path(output)
    output.mkdir(parents=True)
    protocol_path = Path(__file__).resolve().parents[2] / "docs" / "PHASE12_PROTOCOL.md"
    report = {
        "status": "failed",
        "phase": 12,
        "work_package": "WP1 steady conduction analytic benchmark",
        "protocol_sha256": digest(protocol_path) if protocol_path.is_file() else None,
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "gmsh": gmsh.__version__, "scikit_fem": skfem.__version__,
            "meshio": meshio.__version__, "numpy": np.__version__,
        },
        "spec": {
            "units": "mm-W-K", "conductivity_w_per_mm_k": CONDUCTIVITY,
            "hot_temperature_k": T_HOT, "cold_temperature_k": T_COLD,
            "box_mm": [LENGTH, WIDTH, THICKNESS], "levels_mm": LEVELS_MM,
            "element": "P1 tetrahedra", "solver": "scikit-fem",
        },
        "levels": {},
    }
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("Mesh.RandomSeed", 1)
    try:
        step = output / "geometry.step"
        export_step(step, 0.0)
        report["step_sha256"] = digest(step)
        for size in LEVELS_MM:
            level = f"h{size:g}".replace(".", "p")
            level_dir = output / level
            level_dir.mkdir()
            mesh_path = level_dir / "mesh.msh"
            cad_binding = generate_mesh(step, mesh_path, size)
            mesh, binding, audit = verify_mesh(mesh_path)
            started = time.perf_counter()
            basis, coefficients, result = solve_conduction(mesh, binding)
            result["solve_time_s"] = float(time.perf_counter() - started)
            result["mesh_sha256"] = audit["mesh_sha256"]
            result["tetrahedra"] = int(audit["metrics"]["tetrahedra"])
            require(result["temperature_l2_error_k"] <= 1e-8,
                    f"Temperature L2 error exceeds Gate at {size} mm")
            require(result["relative_heat_flow_error"] <= 1e-8,
                    f"Heat-flow error exceeds Gate at {size} mm")
            require(abs(result["energy_balance_residual_w"]) <= 1e-8,
                    f"Energy balance exceeds Gate at {size} mm")
            write_json(level_dir / "result.json", {
                "cad": cad_binding, "mesh_and_solver": binding,
                "audit": audit, "result": result,
            })
            report["levels"][level] = result
        first, second = (report["levels"][f"h{size:g}".replace(".", "p")]
                         for size in LEVELS_MM)
        for field in ("total_heat_flow_w", "heat_flux_x_w_per_mm2", "mean_dT_dx_k_per_mm"):
            require(math.isclose(first[field], second[field], rel_tol=1e-7, abs_tol=1e-10),
                    f"Conduction mesh independence check failed for {field}")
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
    parser.add_argument("--output", required=True, type=Path,
                        help="New directory for Phase 12 conduction evidence")
    args = parser.parse_args()
    try:
        report = run(args.output)
        require(report["status"] == "passed", "Phase 12 conduction report failed")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 12 conduction check passed: {args.output}")


if __name__ == "__main__":
    main()
