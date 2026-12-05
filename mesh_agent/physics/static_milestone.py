"""Reproducible STEP-to-static-elasticity benchmark for a bar and two plates."""

import argparse
from hashlib import file_digest
import json
import math
from pathlib import Path
import platform
import shutil

import gmsh
import meshio
import numpy as np
import skfem
from skfem import Basis, ElementTetP1, ElementVector, FacetBasis, LinearForm
from skfem import asm, condense, solve
from skfem.models.elasticity import lame_parameters, linear_elasticity

from ..config import MeshSettings
from ..step_evaluator import evaluate_step_mesh
from ..step_mesher import configure_mesh, load_step

LENGTH, WIDTH, THICKNESS = 40.0, 24.0, 6.0
CENTER = np.array([LENGTH / 2, WIDTH / 2])
E, NU, TRACTION = 210_000.0, 0.3, 10.0
BAND = 2.0
GEOMETRY_TOL = 2e-6
BALANCE_TOL = 0.001
BAR_ERROR_TOL = 0.01
PLATE_CHANGE_TOL = {"end_mean_ux_mm": 0.02, "annulus_mean_sigma_xx_mpa": 0.05}
PLANES = {
    "fixed_end": (0, 0.0), "load_end": (0, LENGTH),
    "y_min": (1, 0.0), "y_max": (1, WIDTH),
    "z_min": (2, 0.0), "z_max": (2, THICKNESS),
}
CASES = {"bar": 0.0, "plate-r4": 4.0, "plate-r6": 6.0}
LEVELS = {"coarse": 2.6, "medium": 1.8, "fine": 1.25}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def export_step(path, radius):
    gmsh.model.add("parameterized_plate")
    occ = gmsh.model.occ
    plate = occ.addBox(0, 0, 0, LENGTH, WIDTH, THICKNESS)
    if radius:
        hole = occ.addCylinder(*CENTER, -1, 0, 0, THICKNESS + 2, radius)
        occ.cut([(3, plate)], [(3, hole)])
    occ.synchronize()
    gmsh.write(str(path))
    gmsh.model.remove()


def expected_areas(radius):
    cap_area = LENGTH * WIDTH - math.pi * radius**2
    areas = {
        "fixed_end": WIDTH * THICKNESS, "load_end": WIDTH * THICKNESS,
        "y_min": LENGTH * THICKNESS, "y_max": LENGTH * THICKNESS,
        "z_min": cap_area, "z_max": cap_area,
    }
    if radius:
        areas["bore"] = 2 * math.pi * radius * THICKNESS
    return areas


def bind_cad(solid, surfaces, radius):
    groups = {}
    for name, area in expected_areas(radius).items():
        if name == "bore":
            matches = [s for s in surfaces if s["type"] == "Cylinder"]
        else:
            axis, coord = PLANES[name]
            matches = [
                s for s in surfaces if s["type"] == "Plane"
                and all(abs(s["bounding_box_mm"][i] - coord) <= GEOMETRY_TOL
                        for i in (axis, axis + 3))
            ]
        require(len(matches) == 1, f"Expected one CAD face for {name}, found {len(matches)}")
        face = matches[0]
        measured = gmsh.model.occ.getMass(2, face["tag"])
        require(math.isclose(measured, area, rel_tol=1e-7), f"CAD area mismatch for {name}")
        groups[name] = {**face, "cad_area_mm2": measured}
    require(len({s["tag"] for s in groups.values()}) == len(surfaces) == len(groups),
            "CAD boundary coverage is incomplete or ambiguous")
    volume = (LENGTH * WIDTH - math.pi * radius**2) * THICKNESS
    require(math.isclose(gmsh.model.occ.getMass(3, solid), volume, rel_tol=1e-7),
            "CAD volume does not match the declared template")
    return groups


def generate_mesh(step, path, radius, size):
    solid, surfaces = load_step(step)
    binding = bind_cad(solid, surfaces, radius)
    groups = {name: [face["tag"]] for name, face in binding.items()}
    configure_mesh(
        MeshSettings(global_size_mm=size, local_size_mm=size * 0.52,
                     transition_distance_mm=BAND),
        solid, groups["bore" if radius else "load_end"], (), boundary_groups=groups,
    )
    gmsh.option.setNumber("Mesh.Binary", 1)
    gmsh.model.mesh.generate(3)
    gmsh.write(str(path))
    gmsh.model.remove()
    return binding


def verified_mesh(path, radius):
    areas = expected_areas(radius)
    audit = evaluate_step_mesh(path, boundary_groups=tuple(areas))
    require(audit["status"] == "passed", "; ".join(audit["failures"]))
    data = meshio.gmsh.read(path)
    mesh = skfem.MeshTet(np.ascontiguousarray(data.points.T),
                         np.ascontiguousarray(data.cells_dict["tetra"].T))
    faces = mesh.facets.T
    exterior = {tuple(faces[i]): i for i in mesh.boundary_facets()}
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    binding = {}
    for name, area in areas.items():
        group_id = int(data.field_data[name][0])
        cells = triangles[tags == group_id]
        require(len(cells) > 0, f"Empty mesh group {name}")
        points = data.points[cells]
        if name == "bore":
            radial_distance = np.linalg.norm(points[:, :, :2] - CENTER, axis=2)
            error = np.max(np.abs(radial_distance - radius))
        else:
            axis, coord = PLANES[name]
            error = np.max(np.abs(points[:, :, axis] - coord))
        require(error < GEOMETRY_TOL, f"Mesh group on the wrong geometry: {name}")
        mesh_area = np.linalg.norm(
            np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]), axis=1,
        ).sum() / 2
        curved = radius and name in {"bore", "z_min", "z_max"}
        require(math.isclose(mesh_area, area, rel_tol=0.025 if curved else 1e-7),
                f"Mesh area mismatch for {name}")
        facet_ids = np.array(sorted(exterior[tuple(sorted(cell))] for cell in cells))
        binding[name] = {
            "physical_group": group_id, "solver_facets": facet_ids.tolist(),
            "mesh_area_mm2": float(mesh_area), "max_vertex_offset_mm": float(error),
        }
    return mesh, binding, audit


@LinearForm
def unit_axial_load(v, w):
    return v[0]


def elastic_solve(mesh, binding, radius):
    element = ElementVector(ElementTetP1())
    basis = Basis(mesh, element)
    load_basis = FacetBasis(mesh, element, facets=binding["load_end"]["solver_facets"])
    area_weights = asm(unit_axial_load, load_basis)
    load = TRACTION * area_weights
    require(math.isclose(float(load.sum()), TRACTION * WIDTH * THICKNESS, rel_tol=1e-7),
            "Incorrect assembled axial force")

    components = {"fixed_end": ("u^1", "u^2", "u^3")} if radius else {
        "fixed_end": ("u^1",), "y_min": ("u^2",), "z_min": ("u^3",),
    }
    for name, axes in components.items():
        nodes = basis.get_dofs(binding[name]["solver_facets"]).nodal
        binding[name]["fixed_dofs"] = np.unique([nodes[axis] for axis in axes]).tolist()
        binding[name]["fixed_components"] = list(axes)
    fixed = np.unique(np.concatenate([binding[name]["fixed_dofs"] for name in components]))
    lam, mu = lame_parameters(E, NU)
    stiffness = asm(linear_elasticity(lam, mu), basis)
    displacement = solve(*condense(stiffness, load, D=fixed))
    require(np.all(np.isfinite(displacement)), "Nonfinite solution")

    residual = stiffness @ displacement - load
    reaction = np.zeros_like(residual)
    reaction[fixed] = residual[fixed]
    applied = load[basis.nodal_dofs].T
    support = reaction[basis.nodal_dofs].T
    force_error = np.linalg.norm((applied + support).sum(axis=0)) / load.sum()
    moment_error = np.linalg.norm(np.cross(mesh.p.T, applied + support).sum(axis=0))
    moment_error /= load.sum() * LENGTH
    free_error = np.linalg.norm(residual - reaction, ord=np.inf) / load.sum()
    require(max(force_error, moment_error) < BALANCE_TOL and free_error < 1e-8,
            "Force/moment balance or free-DOF residual failed")

    result = {
        "dofs": int(basis.N), "applied_force_n": applied.sum(axis=0).tolist(),
        "reaction_force_n": support.sum(axis=0).tolist(),
        "relative_force_residual": float(force_error),
        "relative_moment_residual": float(moment_error),
        "relative_free_dof_residual": float(free_error),
        "end_mean_ux_mm": float(area_weights @ displacement / area_weights.sum()),
    }
    if radius:
        region = Basis(mesh, element, intorder=5)
        position = region.global_coordinates()
        distance = np.hypot(position[0] - CENTER[0], position[1] - CENTER[1])
        weights = region.dx * ((distance >= radius) & (distance <= radius + BAND))
        volume = float(weights.sum())
        exact_volume = math.pi * ((radius + BAND)**2 - radius**2) * THICKNESS
        require(math.isclose(volume, exact_volume, rel_tol=0.06), "Annulus integration volume mismatch")
        gradient = basis.interpolate(displacement).grad[..., 0]  # P1 gradient is cellwise constant
        axial_stress = 2 * mu * gradient[0, 0] + lam * np.trace(gradient, axis1=0, axis2=1)
        result["annulus_mean_sigma_xx_mpa"] = float(axial_stress @ weights.sum(axis=1) / volume)
        result["annulus_integrated_volume_mm3"] = volume
    else:
        exact = TRACTION * LENGTH / E
        error = abs(result["end_mean_ux_mm"] - exact) / exact
        require(error <= BAR_ERROR_TOL, f"Bar analytic displacement failed: relative error {error:.3g}")
        result.update(analytic_end_ux_mm=exact, relative_analytic_error=error)
    return result


def run(output, replay=None):
    output.mkdir(parents=True)
    results = {}
    report = {
        "status": "failed", "cases": results,
        "environment": {"platform": platform.platform(), "python": platform.python_version(),
                        "gmsh": gmsh.__version__, "scikit_fem": skfem.__version__,
                        "meshio": meshio.__version__, "numpy": np.__version__},
        "spec": {"units": "N-mm-MPa", "solver": "scikit-fem P1 tetrahedra",
                 "box_mm": [LENGTH, WIDTH, THICKNESS], "radii_mm": CASES,
                 "global_sizes_mm": LEVELS, "youngs_modulus_mpa": E, "poisson": NU,
                 "traction_mpa": TRACTION, "annulus_width_mm": BAND,
                 "relative_balance_tolerance": BALANCE_TOL,
                 "bar_relative_displacement_tolerance": BAR_ERROR_TOL,
                 "plate_relative_mesh_change_tolerances": PLATE_CHANGE_TOL},
    }
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("Mesh.RandomSeed", 1)
    try:
        prior = json.loads((replay / "report.json").read_text()) if replay else None
        if prior:
            require(prior["status"] == "passed" and prior["spec"] == report["spec"],
                    "Replay requires a passing archive using the same benchmark specification")
        for name, radius in CASES.items():
            case_dir = output / name
            case_dir.mkdir()
            step = case_dir / "geometry.step"
            if prior:
                shutil.copyfile(replay / name / step.name, step)
                require(digest(step) == prior["cases"][name]["step_sha256"],
                        f"STEP hash does not match archive: {name}")
            else:
                export_step(step, radius)
            levels = {}
            results[name] = {"step_sha256": digest(step), "levels": levels}
            for level, size in (LEVELS.items() if radius else (("coarse", LEVELS["coarse"]),)):
                mesh_path = case_dir / f"{level}.msh"
                cad_binding = generate_mesh(step, mesh_path, radius, size)
                mesh, mesh_binding, audit = verified_mesh(mesh_path, radius)
                result = elastic_solve(mesh, mesh_binding, radius)
                result["mesh_sha256"] = audit["mesh_sha256"]
                result["tetrahedra"] = audit["metrics"]["tetrahedra"]
                write_json(case_dir / f"{level}.json", {
                    "cad": cad_binding, "mesh_and_solver": mesh_binding, "audit": audit, "result": result,
                })
                levels[level] = result
        fields = tuple(PLATE_CHANGE_TOL)
        for name in ("plate-r4", "plate-r6"):
            levels = results[name]["levels"]
            changes = {key: abs(levels["fine"][key] - levels["medium"][key]) / abs(levels["fine"][key])
                       for key in fields}
            results[name]["fine_vs_medium_relative_change"] = changes
            require(all(changes[key] < PLATE_CHANGE_TOL[key] for key in fields),
                    f"Mesh refinement change exceeded the benchmark limit for {name}: {changes}")
        report["fine_delta_r6_minus_r4"] = {
            key: results["plate-r6"]["levels"]["fine"][key] - results["plate-r4"]["levels"]["fine"][key]
            for key in fields
        }
        if prior:
            for name, case in results.items():
                for level, result in case["levels"].items():
                    for field in fields:
                        if field in result:
                            expected = prior["cases"][name]["levels"][level][field]
                            require(math.isclose(result[field], expected, rel_tol=1e-7, abs_tol=1e-10),
                                    f"Replay differs for {name}/{level}/{field}")
            report["replay_of_report_sha256"] = digest(replay / "report.json")
        report["status"] = "passed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        gmsh.finalize()
        write_json(output / "report.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New directory for benchmark artifacts")
    parser.add_argument("--replay", type=Path, help="Prior passing archive with STEP inputs and report")
    args = parser.parse_args()
    try:
        run(args.output, args.replay)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
