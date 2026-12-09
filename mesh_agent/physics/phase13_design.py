"""Phase 13 WP1 variable-thickness design and high-precision candidate rerun."""

import argparse
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import platform
import time

import gmsh
import meshio
import numpy as np
import skfem
from skfem import Basis, ElementTetP1, ElementVector, FacetBasis, LinearForm
from skfem import asm, condense, solve
from skfem.models.elasticity import lame_parameters, linear_elasticity

from ..config import MeshSettings
from ..geometry3d import analyze_step
from ..step_evaluator import evaluate_step_mesh
from ..step_mesher import configure_mesh, load_step
from .calculix import _annulus_stress, find_ccx, parse_dat, run_ccx
from .phase11_reference import (
    INTEGRATION_GATES, INTEGRATION_ORDERS, TARGET_TOLERANCES,
    annulus_integral, digest, process_peak_rss_mb, relative_difference,
    require, summarize_reference, write_json, write_sha256sums,
)

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase13_design_problem.json"
PROTOCOL_PATH = ROOT / "docs" / "PHASE13_PROTOCOL.md"


def load_problem():
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


PROBLEM = load_problem()
LENGTH = float(PROBLEM["geometry"]["length_mm"])
WIDTH = float(PROBLEM["geometry"]["width_mm"])
CENTER = np.array(PROBLEM["geometry"]["hole_center_mm"], dtype=float)
E = float(PROBLEM["material"]["youngs_modulus_mpa"])
NU = float(PROBLEM["material"]["poisson_ratio"])
DENSITY = float(PROBLEM["material"]["density_tonne_per_mm3"])
TRACTION = float(PROBLEM["load_case"]["load_end"]["pressure_mpa"])
BAND = float(PROBLEM["high_precision_rerun"]["targets"]["annulus_mean_sigma_xx_mpa"]["bore_band_mm"])
MAX_TETRAHEDRA = int(PROBLEM["high_precision_rerun"]["mesh"]["max_tetrahedra_per_level"])
CROSS_SOLVER_TOLERANCE = float(PROBLEM["high_precision_rerun"]["cross_solver_relative_tolerance"])
FORCE_BALANCE_TOLERANCE = float(PROBLEM["high_precision_rerun"]["force_balance_relative_tolerance"])
REGIONS = ("fixed_end", "load_end", "y_min", "y_max", "z_min", "z_max", "bore")
SCREENING_RADII_MM = (3.0, 3.5, 4.0, 4.5, 5.0, 5.5)
SCREENING_THICKNESSES_MM = (4.5, 5.0, 5.5, 6.0)


@dataclass(frozen=True)
class Design:
    radius_mm: float
    thickness_mm: float

    def __post_init__(self):
        radius_domain = PROBLEM["geometry"]["variables"]["radius_mm"]
        thickness_domain = PROBLEM["geometry"]["variables"]["thickness_mm"]
        require(type(self.radius_mm) in (int, float) and math.isfinite(self.radius_mm)
                and radius_domain["min"] <= self.radius_mm <= radius_domain["max"],
                f"Radius outside frozen domain {radius_domain}")
        require(type(self.thickness_mm) in (int, float) and math.isfinite(self.thickness_mm)
                and thickness_domain["min"] <= self.thickness_mm <= thickness_domain["max"],
                f"Thickness outside frozen domain {thickness_domain}")

    def validate(self):
        self.__post_init__()

    @property
    def volume_mm3(self):
        return float((LENGTH * WIDTH - math.pi * self.radius_mm**2) * self.thickness_mm)

    @property
    def mass_g(self):
        return float(self.volume_mm3 * DENSITY * 1e6)

    @property
    def name(self):
        return f"r{self.radius_mm:g}-t{self.thickness_mm:g}"

    def to_dict(self):
        return {"radius_mm": float(self.radius_mm), "thickness_mm": float(self.thickness_mm),
                "volume_mm3": self.volume_mm3, "mass_g": self.mass_g}


def validate_mesh_sizes(global_size, local_size):
    require(type(global_size) in (int, float) and math.isfinite(global_size) and global_size > 0,
            "Global mesh size must be a finite positive number")
    require(type(local_size) in (int, float) and math.isfinite(local_size) and local_size > 0,
            "Local mesh size must be a finite positive number")
    require(local_size < global_size, "Local mesh size must be smaller than global size")


def expected_areas(design):
    design.validate()
    cap_area = LENGTH * WIDTH - math.pi * design.radius_mm**2
    return {
        "fixed_end": WIDTH * design.thickness_mm,
        "load_end": WIDTH * design.thickness_mm,
        "y_min": LENGTH * design.thickness_mm,
        "y_max": LENGTH * design.thickness_mm,
        "z_min": cap_area,
        "z_max": cap_area,
        "bore": 2 * math.pi * design.radius_mm * design.thickness_mm,
    }


def export_step(path, design):
    design.validate()
    path = Path(path)
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    try:
        gmsh.model.add("phase13_plate")
        plate = gmsh.model.occ.addBox(0, 0, 0, LENGTH, WIDTH, design.thickness_mm)
        hole = gmsh.model.occ.addCylinder(
            CENTER[0], CENTER[1], -1.0, 0.0, 0.0, design.thickness_mm + 2.0,
            design.radius_mm,
        )
        gmsh.model.occ.cut([(3, plate)], [(3, hole)])
        gmsh.model.occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()
    return path


def bind_design(analysis, design):
    design.validate()
    require(analysis["entity_counts"]["solids"] == 1
            and analysis["entity_counts"]["surfaces"] == 7,
            f"Unexpected Phase 13 geometry topology: {analysis['entity_counts']}")
    require(len(analysis["solids"]) == 1, "Phase 13 geometry must contain one solid")
    volume = float(analysis["solids"][0]["volume_mm3"])
    require(math.isclose(volume, design.volume_mm3, rel_tol=1e-7),
            "Phase 13 CAD volume does not match design parameters")
    areas = expected_areas(design)
    planes = {
        "fixed_end": (0, 0.0), "load_end": (0, LENGTH),
        "y_min": (1, 0.0), "y_max": (1, WIDTH),
        "z_min": (2, 0.0), "z_max": (2, design.thickness_mm),
    }
    regions = {}
    for name in REGIONS:
        if name == "bore":
            candidates = [
                surface for surface in analysis["surfaces"]
                if surface["type"] == "Cylinder"
                and np.linalg.norm(np.array(surface["center_mm"][:2]) - CENTER) < 1e-5
                and math.isclose(surface["area_mm2"], areas[name], rel_tol=1e-6)
            ]
        else:
            axis, coordinate = planes[name]
            candidates = [
                surface for surface in analysis["surfaces"]
                if surface["type"] == "Plane"
                and all(abs(surface["bounding_box_mm"][index] - coordinate) <= 2e-6
                        for index in (axis, axis + 3))
                and math.isclose(surface["area_mm2"], areas[name], rel_tol=1e-6)
            ]
        require(len(candidates) == 1, f"Semantic region {name} expected one candidate, found {len(candidates)}")
        surface = candidates[0]
        regions[name] = {
            "status": "bound", "mapping_type": "one_to_one",
            "selected_tags": [surface["tag"]], "cad_area_mm2": float(surface["area_mm2"]),
            "center_mm": surface["center_mm"], "normal": surface["normal"],
            "rule": "cylinder_type_center_area" if name == "bore" else "plane_type_position_area",
        }
    selected = [tag for region in regions.values() for tag in region["selected_tags"]]
    require(len(selected) == len(set(selected)) == 7
            and set(selected) == {surface["tag"] for surface in analysis["surfaces"]},
            "Phase 13 semantic binding does not cover every CAD surface exactly once")
    return {
        "template_version": "phase13-centered-hole-v1",
        "design": design.to_dict(), "geometry_sha256": analysis["sha256"],
        "cad_volume_mm3": volume, "regions": regions,
        "coverage": {"surface_count": 7, "bound_count": 7, "complete": True},
    }


def generate_mesh(step, mesh_path, design, cad_binding, size):
    validate_mesh_sizes(size, size * 0.52)
    require(digest(step) == cad_binding["geometry_sha256"],
            "STEP hash does not match the Phase 13 CAD binding")
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.NumThreads", 1)
    gmsh.option.setNumber("Mesh.RandomSeed", 1)
    try:
        solid, _ = load_step(step)
        groups = {name: list(cad_binding["regions"][name]["selected_tags"]) for name in REGIONS}
        settings = MeshSettings(
            global_size_mm=size, local_size_mm=size * 0.52,
            transition_distance_mm=BAND, max_tetrahedra=MAX_TETRAHEDRA,
        )
        configure_mesh(settings, solid, groups["bore"], (), boundary_groups=groups)
        gmsh.model.mesh.generate(3)
        types, element_groups, _ = gmsh.model.mesh.getElements(3, solid)
        tetra_type = gmsh.model.mesh.getElementType("Tetrahedron", 1)
        require(list(types) == [tetra_type] and len(element_groups[0]) > 0,
                "Phase 13 mesh did not produce first-order tetrahedra")
        elements = element_groups[0]
        require(len(elements) <= MAX_TETRAHEDRA,
                f"Phase 13 mesh has {len(elements)} tetrahedra, above {MAX_TETRAHEDRA}")
        determinants = np.asarray(gmsh.model.mesh.getElementQualities(elements, "minDetJac"))
        qualities = np.asarray(gmsh.model.mesh.getElementQualities(elements, "minSICN"))
        require(np.all(np.isfinite(determinants) & (determinants > 0)),
                "Phase 13 mesh has nonpositive or nonfinite Jacobians")
        require(np.all(np.isfinite(qualities) & (qualities > 0)),
                "Phase 13 mesh has nonpositive or nonfinite SICN")
        gmsh.option.setNumber("Mesh.Binary", 1)
        gmsh.write(str(mesh_path))
        return {
            "tetrahedra": int(len(elements)), "min_det_jac": float(determinants.min()),
            "min_sicn": float(qualities.min()), "global_size_mm": float(size),
            "local_size_mm": float(size * 0.52),
        }
    finally:
        gmsh.finalize()


def verify_mesh(mesh_path, design, cad_binding):
    audit = evaluate_step_mesh(mesh_path, boundary_groups=REGIONS)
    require(audit["status"] == "passed", "; ".join(audit["failures"]))
    data = meshio.gmsh.read(mesh_path)
    require(set(data.field_data) == {"solid", *REGIONS},
            f"Unexpected Phase 13 physical groups: {sorted(data.field_data)}")
    tetra = data.cells_dict["tetra"]
    vertices = data.points[tetra]
    jacobian = (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1)
    mesh_volume = float(np.linalg.det(jacobian).sum() / 6.0)
    volume_error = relative_difference(mesh_volume, cad_binding["cad_volume_mm3"])
    require(volume_error <= 0.01, f"Phase 13 mesh volume error is {volume_error:.3%}")

    mesh = skfem.MeshTet(np.ascontiguousarray(data.points.T),
                         np.ascontiguousarray(tetra.T))
    facets = mesh.facets.T
    exterior = {tuple(facets[index]): index for index in mesh.boundary_facets()}
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    areas = expected_areas(design)
    planes = {
        "fixed_end": (0, 0.0), "load_end": (0, LENGTH),
        "y_min": (1, 0.0), "y_max": (1, WIDTH),
        "z_min": (2, 0.0), "z_max": (2, design.thickness_mm),
    }
    binding = {}
    region_metrics = {}
    for name in REGIONS:
        group_id = int(data.field_data[name][0])
        cells = triangles[tags == group_id]
        require(len(cells) > 0, f"Empty Phase 13 mesh group: {name}")
        points = data.points[cells]
        if name == "bore":
            offset = float(np.max(np.abs(np.hypot(points[:, :, 0] - CENTER[0],
                                                  points[:, :, 1] - CENTER[1])
                                         - design.radius_mm)))
        else:
            axis, coordinate = planes[name]
            offset = float(np.max(np.abs(points[:, :, axis] - coordinate)))
        require(offset < 2e-6, f"Phase 13 mesh group is on the wrong geometry: {name}")
        area = float(np.linalg.norm(
            np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]), axis=1,
        ).sum() / 2.0)
        area_error = relative_difference(area, areas[name])
        tolerance = 0.025 if name in {"bore", "z_min", "z_max"} else 1e-7
        require(area_error <= tolerance, f"Phase 13 mesh area mismatch for {name}: {area_error:.3%}")
        facet_ids = np.array(sorted(exterior[tuple(sorted(cell))] for cell in cells))
        binding[name] = {
            "physical_group": group_id, "solver_facets": facet_ids.tolist(),
            "mesh_area_mm2": area, "max_vertex_offset_mm": offset,
        }
        region_metrics[name] = {"mesh_area_mm2": area, "area_relative_error": area_error,
                                "max_vertex_offset_mm": offset, "triangles": int(len(cells))}
    metrics = {"mesh_volume_mm3": mesh_volume, "volume_relative_error": volume_error,
               "regions": region_metrics}
    return mesh, binding, audit, metrics


def integration_diagnostics(data, stress_by_element, design):
    tetra = data.cells_dict["tetra"]
    vertices = data.points[tetra]
    jacobian = (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1)
    determinant = np.linalg.det(jacobian)
    require(np.all(np.isfinite(determinant) & (determinant > 0)),
            "Phase 13 integration requires positive finite tetrahedra")
    require(set(stress_by_element) == set(range(1, len(tetra) + 1)),
            "CalculiX stress table does not cover every Phase 13 tetrahedron")
    stress = np.array([
        np.mean([row[0] for row in stress_by_element[index + 1]])
        for index in range(len(tetra))
    ])
    first_order, second_order = INTEGRATION_ORDERS
    volume_n8, stress_n8 = annulus_integral(
        vertices, determinant, stress, design.radius_mm,
        order=first_order, center=CENTER, band=BAND,
    )
    volume_n12, stress_n12 = annulus_integral(
        vertices, determinant, stress, design.radius_mm,
        order=second_order, center=CENTER, band=BAND,
    )
    exact_volume = math.pi * ((design.radius_mm + BAND)**2 - design.radius_mm**2) * design.thickness_mm
    diagnostics = {
        "radius_mm": float(design.radius_mm), "band_mm": float(BAND),
        "thickness_mm": float(design.thickness_mm), "center_mm": CENTER.tolist(),
        "exact_volume_mm3": float(exact_volume),
        "volume_n8_mm3": volume_n8, "volume_n12_mm3": volume_n12,
        "stress_n8_mpa": stress_n8, "stress_n12_mpa": stress_n12,
        "volume_relative_error": relative_difference(volume_n12, exact_volume),
        "volume_refinement_delta": relative_difference(volume_n12, volume_n8),
        "stress_refinement_delta": relative_difference(stress_n12, stress_n8),
    }
    diagnostics["gates"] = {
        name: diagnostics[name] <= limit for name, limit in INTEGRATION_GATES.items()
    }
    return diagnostics


@LinearForm
def unit_axial_load(v, w):
    return v[0]


def solve_scikit(mesh, binding, design):
    element = ElementVector(ElementTetP1())
    basis = Basis(mesh, element)
    load_basis = FacetBasis(mesh, element, facets=binding["load_end"]["solver_facets"])
    area_weights = asm(unit_axial_load, load_basis)
    load = TRACTION * area_weights
    expected_force = TRACTION * WIDTH * design.thickness_mm
    require(math.isclose(float(load.sum()), expected_force, rel_tol=1e-7),
            "Incorrect Phase 13 scikit-fem assembled axial force")
    support_nodes = basis.get_dofs(binding["fixed_end"]["solver_facets"]).nodal
    fixed = np.unique(np.concatenate([support_nodes[axis] for axis in ("u^1", "u^2", "u^3")]))
    lam, mu = lame_parameters(E, NU)
    stiffness = asm(linear_elasticity(lam, mu), basis)
    displacement = solve(*condense(stiffness, load, D=fixed))
    require(np.all(np.isfinite(displacement)), "Phase 13 scikit-fem returned nonfinite displacements")
    residual = stiffness @ displacement - load
    reaction = np.zeros_like(residual)
    reaction[fixed] = residual[fixed]
    applied = load[basis.nodal_dofs].T
    support = reaction[basis.nodal_dofs].T
    total_force = float(load.sum())
    force_error = float(np.linalg.norm((applied + support).sum(axis=0)) / total_force)
    moment_error = float(np.linalg.norm(np.cross(mesh.p.T, applied + support).sum(axis=0))
                         / (total_force * LENGTH))
    free_error = float(np.linalg.norm(residual - reaction, ord=np.inf) / total_force)
    require(max(force_error, moment_error) < FORCE_BALANCE_TOLERANCE and free_error < 1e-8,
            "Phase 13 scikit-fem balance or free-DOF residual failed")
    region = Basis(mesh, element, intorder=5)
    position = region.global_coordinates()
    distance = np.hypot(position[0] - CENTER[0], position[1] - CENTER[1])
    weights = region.dx * ((distance >= design.radius_mm) & (distance <= design.radius_mm + BAND))
    volume = float(weights.sum())
    exact_volume = math.pi * ((design.radius_mm + BAND)**2 - design.radius_mm**2) * design.thickness_mm
    require(math.isclose(volume, exact_volume, rel_tol=0.06),
            "Phase 13 scikit-fem annulus integration volume mismatch")
    gradient = basis.interpolate(displacement).grad[..., 0]
    axial_stress = 2 * mu * gradient[0, 0] + lam * np.trace(gradient, axis1=0, axis2=1)
    result = {
        "solver": "scikit-fem P1 tetrahedra", "dofs": int(basis.N),
        "applied_force_n": applied.sum(axis=0).tolist(),
        "reaction_force_n": support.sum(axis=0).tolist(),
        "relative_force_residual": force_error,
        "relative_moment_residual": moment_error,
        "relative_free_dof_residual": free_error,
        "end_mean_ux_mm": float(area_weights @ displacement / area_weights.sum()),
        "annulus_mean_sigma_xx_mpa": float(axial_stress @ weights.sum(axis=1) / volume),
        "annulus_integrated_volume_mm3": volume,
    }
    return result


def _surface_data(data, name):
    group_id = int(data.field_data[name][0])
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    cells = triangles[tags == group_id]
    require(len(cells) > 0, f"Empty Phase 13 mesh group {name}")
    return cells


def _node_set(data, name):
    return np.unique(_surface_data(data, name).ravel() + 1)


def _consistent_load(data, design):
    triangles = _surface_data(data, "load_end")
    vertices = data.points[triangles]
    areas = np.linalg.norm(
        np.cross(vertices[:, 1] - vertices[:, 0], vertices[:, 2] - vertices[:, 0]), axis=1,
    ) / 2.0
    weights = np.zeros(len(data.points))
    np.add.at(weights, triangles.ravel(), np.repeat(areas / 3.0, 3))
    load = TRACTION * weights
    expected = TRACTION * WIDTH * design.thickness_mm
    require(math.isclose(float(load.sum()), expected, rel_tol=1e-7),
            "Incorrect Phase 13 CalculiX assembled axial force")
    return load, float(areas.sum())


def _format_float(value):
    return f"{float(value):.12g}"


def write_calculix_input(data, design, input_path):
    points = data.points
    tetra = data.cells_dict["tetra"]
    require(len(tetra) > 0, "Phase 13 mesh has no tetrahedra")
    surfaces = {name: _node_set(data, name) for name in REGIONS}
    load, load_area = _consistent_load(data, design)
    lines = ["*HEADING", "MeshAgent Phase 13 WP1 candidate high-precision rerun",
             "*NODE, NSET=NALL"]
    lines.extend(f"{index + 1}, {_format_float(x)}, {_format_float(y)}, {_format_float(z)}"
                 for index, (x, y, z) in enumerate(points))
    lines.extend(["*ELEMENT, TYPE=C3D4, ELSET=EALL"])
    lines.extend(f"{index + 1}, " + ", ".join(str(int(node) + 1) for node in cell)
                 for index, cell in enumerate(tetra))

    def write_set(name, nodes):
        lines.append(f"*NSET, NSET={name.upper()}")
        values = [str(int(node)) for node in nodes]
        lines.extend(", ".join(values[index:index + 16]) for index in range(0, len(values), 16))

    for name, nodes in surfaces.items():
        write_set(name, nodes)
    lines.extend([
        "*MATERIAL, NAME=STEEL", "*ELASTIC",
        f"{_format_float(E)}, {_format_float(NU)}",
        "*SOLID SECTION, ELSET=EALL, MATERIAL=STEEL",
        "*BOUNDARY", "FIXED_END, 1, 3", "*STEP", "*STATIC", "*CLOAD",
    ])
    for node, force in enumerate(load, start=1):
        if abs(force) > 1e-14:
            lines.append(f"{node}, 1, {_format_float(force)}")
    lines.extend([
        "*NODE PRINT, NSET=NALL", "U",
        "*NODE PRINT, NSET=FIXED_END", "RF",
        "*EL PRINT, ELSET=EALL", "S", "*END STEP",
    ])
    Path(input_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"applied_force_n": float(load.sum()), "load_area_mm2": load_area,
            "support_nodes": int(len(surfaces["fixed_end"])),
            "constraints": {"FIXED_END": [1, 3]}}


def validate_calculix_input(input_path, expected_force):
    import re

    lines = Path(input_path).read_text(encoding="utf-8").splitlines()
    upper = [line.strip().upper() for line in lines]
    require("*ELEMENT, TYPE=C3D4, ELSET=EALL" in upper, "Phase 13 input has no C3D4 elements")
    require("*STATIC" in upper, "Phase 13 input has no static step")
    node_sets = {}
    current = None
    for line in upper:
        if line.startswith("*NSET"):
            match = re.search(r"NSET=([^,\s]+)", line)
            require(match is not None, "Phase 13 input has an unnamed node set")
            current = match.group(1)
            node_sets[current] = []
        elif line.startswith("*"):
            current = None
        elif current:
            node_sets[current].extend(int(value) for value in line.split(","))
    for name in REGIONS:
        require(node_sets.get(name.upper()), f"Empty Phase 13 node set: {name}")
    elastic_index = upper.index("*ELASTIC")
    elastic = [float(value) for value in lines[elastic_index + 1].split(",")]
    require(len(elastic) == 2 and math.isclose(elastic[0], E, rel_tol=1e-12)
            and math.isclose(elastic[1], NU, rel_tol=1e-12),
            "Phase 13 material/unit mismatch")
    boundary_index = upper.index("*BOUNDARY")
    boundary = []
    for line in lines[boundary_index + 1:]:
        if line.strip().startswith("*"):
            break
        if line.strip():
            boundary.append(line.strip().upper())
    require(boundary == ["FIXED_END, 1, 3"], f"Phase 13 underconstraint: {boundary}")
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
    require(math.isclose(total_load, expected_force, rel_tol=1e-7),
            f"Phase 13 load mismatch: {total_load} != {expected_force}")

    def has_output(card, value):
        return any(upper[index] == card and index + 1 < len(upper)
                   and upper[index + 1] == value for index in range(len(upper) - 1))

    require(has_output("*NODE PRINT, NSET=NALL", "U"), "Phase 13 input is missing U output")
    require(has_output("*NODE PRINT, NSET=FIXED_END", "RF"), "Phase 13 input is missing RF output")
    require(has_output("*EL PRINT, ELSET=EALL", "S"), "Phase 13 input is missing S output")
    return {"node_set_counts": {name: len(node_sets[name.upper()]) for name in REGIONS},
            "youngs_modulus_mpa": elastic[0], "poisson_ratio": elastic[1],
            "applied_force_n": total_load, "constraints": {"FIXED_END": [1, 3]}}


def extract_calculix_results(data, design, dat_path):
    tables = parse_dat(dat_path)
    node_count = len(data.points)
    require(set(tables["displacements"]) == set(range(1, node_count + 1)),
            "CalculiX displacement table does not cover every Phase 13 node")
    displacement = np.array([tables["displacements"][index]
                             for index in range(1, node_count + 1)])
    require(np.all(np.isfinite(displacement)), "CalculiX returned nonfinite Phase 13 displacements")
    load, load_area = _consistent_load(data, design)
    support_nodes = set((_node_set(data, "fixed_end") - 1).tolist())
    reaction = np.zeros_like(displacement)
    for node, force in tables["forces"].items():
        if node - 1 in support_nodes:
            reaction[node - 1] = force
    applied = np.zeros_like(displacement)
    applied[:, 0] = load
    total_force = float(load.sum())
    force_error = float(np.linalg.norm((applied + reaction).sum(axis=0)) / total_force)
    moment_error = float(np.linalg.norm(np.cross(data.points, applied + reaction).sum(axis=0))
                         / (total_force * LENGTH))
    require(force_error < 1e-6 and moment_error < 1e-6,
            f"Phase 13 CalculiX balance failed: {force_error}, {moment_error}")
    weights = load / TRACTION
    diagnostics = integration_diagnostics(data, tables["stresses"], design)
    crosscheck_stress, crosscheck_volume = _annulus_stress(
        data, design.radius_mm, tables["stresses"],
    )
    result = {
        "solver": "CalculiX C3D4", "dofs": node_count * 3,
        "applied_force_n": applied.sum(axis=0).tolist(),
        "reaction_force_n": reaction.sum(axis=0).tolist(),
        "relative_force_residual": force_error,
        "relative_moment_residual": moment_error,
        "end_mean_ux_mm": float(weights @ displacement[:, 0] / weights.sum()),
        "annulus_mean_sigma_xx_mpa": diagnostics["stress_n12_mpa"],
        "annulus_integrated_volume_mm3": diagnostics["volume_n12_mm3"],
        "crosscheck_annulus_mean_sigma_xx_mpa": float(crosscheck_stress),
        "crosscheck_annulus_integrated_volume_mm3": float(crosscheck_volume),
        "load_area_mm2": load_area,
    }
    return result, diagnostics


def solve_level(step, mesh_path, design, cad_binding, size, workdir,
                ccx=None, timeout=300, require_integration_gate=True):
    workdir = Path(workdir)
    workdir.mkdir(parents=True)
    cpu_started = time.process_time()
    wall_started = time.perf_counter()
    mesh_started = time.perf_counter()
    generation = generate_mesh(step, mesh_path, design, cad_binding, size)
    mesh_time = time.perf_counter() - mesh_started
    mesh, binding, audit, mesh_metrics = verify_mesh(mesh_path, design, cad_binding)
    data = meshio.gmsh.read(mesh_path)
    input_path = workdir / "job.inp"
    metadata = write_calculix_input(data, design, input_path)
    metadata["input_validation"] = validate_calculix_input(input_path, metadata["applied_force_n"])
    metadata["mesh_sha256"] = digest(mesh_path)
    metadata["tetrahedra"] = generation["tetrahedra"]
    solve_started = time.perf_counter()
    dat_path, stdout = run_ccx(input_path, workdir, ccx, timeout)
    solve_time = time.perf_counter() - solve_started
    result, diagnostics = extract_calculix_results(data, design, dat_path)
    if require_integration_gate:
        require(all(diagnostics["gates"].values()),
                f"Phase 13 annulus integration gate failed: {diagnostics['gates']}")
    targets = {
        "end_mean_ux_mm": float(result["end_mean_ux_mm"]),
        "annulus_mean_sigma_xx_mpa": float(diagnostics["stress_n12_mpa"]),
    }
    cost = {
        "mesh_wall_time_s": float(mesh_time), "solve_wall_time_s": float(solve_time),
        "total_wall_time_s": float(time.perf_counter() - wall_started),
        "cpu_time_s": float(time.process_time() - cpu_started),
        "process_peak_rss_mb": process_peak_rss_mb(),
    }
    record = {
        "level": Path(mesh_path).stem, "global_size_mm": float(size),
        "mesh_sha256": digest(mesh_path), "tetrahedra": generation["tetrahedra"],
        "dofs": int(result["dofs"]), "targets": targets,
        "integration": diagnostics, "mesh_metrics": mesh_metrics,
        "generation": generation, "cost": cost,
    }
    write_json(workdir / "result.json", {
        "metadata": metadata, "audit": audit, "mesh_binding": binding,
        "solver_result": result, "targets": targets, "integration": diagnostics,
        "mesh_metrics": mesh_metrics, "generation": generation, "cost": cost,
    })
    return record, mesh, binding, result


def crosscheck_scikit(mesh, binding, design, calculix_result):
    scikit_result = solve_scikit(mesh, binding, design)
    fields = ("end_mean_ux_mm", "annulus_mean_sigma_xx_mpa")
    differences = {
        "end_mean_ux_mm": relative_difference(
            float(calculix_result["end_mean_ux_mm"]), float(scikit_result["end_mean_ux_mm"]),
        ),
        "annulus_mean_sigma_xx_mpa": relative_difference(
            float(calculix_result["crosscheck_annulus_mean_sigma_xx_mpa"]),
            float(scikit_result["annulus_mean_sigma_xx_mpa"]),
        ),
    }
    require(max(differences.values()) <= CROSS_SOLVER_TOLERANCE,
            f"Phase 13 cross-solver mismatch: {differences}")
    return {"scikit_result": scikit_result, "relative_differences": differences,
            "tolerance": CROSS_SOLVER_TOLERANCE, "status": "passed"}


def _constraint_evaluation(summary, records):
    limits = {item["name"]: float(item["limit"]) for item in PROBLEM["constraints"]}
    evaluation = {}
    for name, limit in limits.items():
        reference = summary[name]
        integration_uncertainty = (
            float(records[-1]["integration"]["stress_refinement_delta"])
            if name == "annulus_mean_sigma_xx_mpa" else 0.0
        )
        upper_bound = float(reference["reference_value"]
                            * (1.0 + reference["reference_uncertainty"]
                               + integration_uncertainty))
        evaluation[name] = {
            "limit": limit, "reference_value": reference["reference_value"],
            "reference_uncertainty": reference["reference_uncertainty"],
            "integration_uncertainty": integration_uncertainty,
            "conservative_upper_bound": upper_bound,
            "margin": float(limit - upper_bound),
            "normalized_margin": float((limit - upper_bound) / limit),
            "feasible": upper_bound <= limit,
        }
    return evaluation


def evaluate_candidate(design, output, ccx=None, timeout=300):
    design.validate()
    output = Path(output)
    output.mkdir(parents=True)
    step = export_step(output / "geometry.step", design)
    analysis = analyze_step(step)
    cad_binding = bind_design(analysis, design)
    write_json(output / "design.json", design.to_dict())
    write_json(output / "geometry.json", analysis)
    write_json(output / "cad-binding.json", cad_binding)
    sizes = PROBLEM["high_precision_rerun"]["mesh_sizes_mm"]
    level_names = ("fine", "finer", "finest")
    records = []
    crosscheck = None
    for index, (level, size) in enumerate(zip(level_names, sizes)):
        mesh_path = output / f"{level}.msh"
        record, mesh, binding, result = solve_level(
            step, mesh_path, design, cad_binding, size, output / level,
            ccx, timeout, require_integration_gate=True,
        )
        records.append(record)
        if index == 0:
            crosscheck = crosscheck_scikit(mesh, binding, design, result)
        del mesh, binding, result
    summary = summarize_reference(records)
    constraints = _constraint_evaluation(summary, records)
    baseline = PROBLEM["objective"]["baseline"]
    mass_reduction = float((baseline["mass_g"] - design.mass_g) / baseline["mass_g"])
    feasible = all(item["feasible"] for item in constraints.values())
    minimum_reduction = float(PROBLEM["recommendation"]["minimum_mass_reduction_fraction"])
    recommendable = feasible and mass_reduction >= minimum_reduction
    report = {
        "status": "passed", "design": design.to_dict(), "step_sha256": digest(step),
        "levels": records, "summary": summary, "crosscheck": crosscheck,
        "constraints": constraints, "mass_reduction_fraction": mass_reduction,
        "minimum_mass_reduction_fraction": minimum_reduction,
        "feasible": feasible, "recommendable": recommendable,
    }
    write_json(output / "targets.json", {
        "finest": records[-1]["targets"], "constraints": constraints,
        "mass_reduction_fraction": mass_reduction,
    })
    write_json(output / "uncertainty.json", summary)
    write_json(output / "report.json", report)
    return report


def screen_candidate(design, output, ccx=None, timeout=300):
    design.validate()
    output = Path(output)
    output.mkdir(parents=True)
    step = export_step(output / "geometry.step", design)
    analysis = analyze_step(step)
    cad_binding = bind_design(analysis, design)
    write_json(output / "design.json", design.to_dict())
    write_json(output / "geometry.json", analysis)
    write_json(output / "cad-binding.json", cad_binding)
    size = float(PROBLEM["pilot_budget"]["screening_mesh_size_mm"])
    record, mesh, binding, result = solve_level(
        step, output / "screening.msh", design, cad_binding, size,
        output / "screening", ccx, timeout, require_integration_gate=False,
    )
    del mesh, binding, result
    limits = {item["name"]: float(item["limit"]) for item in PROBLEM["constraints"]}
    raw_constraints = {
        name: {"value": record["targets"][name], "limit": limit,
               "met": record["targets"][name] <= limit}
        for name, limit in limits.items()
    }
    baseline_mass = float(PROBLEM["objective"]["baseline"]["mass_g"])
    report = {
        "status": "passed", "design": design.to_dict(), "step_sha256": digest(step),
        "level": record, "raw_constraints": raw_constraints,
        "raw_constraints_met": all(item["met"] for item in raw_constraints.values()),
        "integration_gates_pass": all(record["integration"]["gates"].values()),
        "mass_reduction_fraction": float((baseline_mass - design.mass_g) / baseline_mass),
    }
    write_json(output / "report.json", report)
    return report


def _default_screening_designs():
    return [Design(radius, thickness)
            for radius in SCREENING_RADII_MM
            for thickness in SCREENING_THICKNESSES_MM]


def _select_candidates(screening, baseline, maximum):
    valid = [record for record in screening if record["status"] == "passed"]
    minimum = float(PROBLEM["recommendation"]["minimum_mass_reduction_fraction"])
    preferred = [record for record in valid
                 if record["raw_constraints_met"]
                 and record["mass_reduction_fraction"] >= minimum]
    pool = preferred or valid
    pool = sorted(pool, key=lambda record: record["design"]["mass_g"])
    selected = []
    for record in pool:
        design = Design(record["design"]["radius_mm"], record["design"]["thickness_mm"])
        if design == baseline:
            continue
        selected.append(design)
        if len(selected) >= maximum:
            break
    return selected


def run(output, ccx=None, timeout=300, screening_designs=None,
        max_high_precision_candidates=None):
    output = Path(output)
    output.mkdir(parents=True)
    baseline_values = PROBLEM["objective"]["baseline"]
    baseline = Design(baseline_values["radius_mm"], baseline_values["thickness_mm"])
    screening_designs = (_default_screening_designs()
                         if screening_designs is None else list(screening_designs))
    maximum = int(PROBLEM["pilot_budget"]["max_high_precision_candidates_per_pilot"]
                  if max_high_precision_candidates is None
                  else max_high_precision_candidates)
    report = {
        "status": "failed", "phase": 13, "work_package": "WP1",
        "protocol_sha256": digest(PROTOCOL_PATH),
        "config_sha256": digest(CONFIG_PATH),
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "gmsh": gmsh.__version__, "scikit_fem": skfem.__version__,
            "meshio": meshio.__version__, "numpy": np.__version__, "ccx": find_ccx(ccx),
        },
        "spec": PROBLEM,
        "baseline": baseline.to_dict(),
        "screening": [], "high_precision": {}, "recommendation": None,
    }
    try:
        for design in screening_designs:
            case_dir = output / "screening" / design.name
            try:
                record = screen_candidate(design, case_dir, ccx, timeout)
            except Exception as error:
                record = {"status": "failed", "design": design.to_dict(), "error": str(error)}
                case_dir.mkdir(parents=True, exist_ok=True)
                write_json(case_dir / "failure.json", record)
            report["screening"].append(record)
        selected = _select_candidates(report["screening"], baseline, maximum)
        report["selected_candidates"] = [design.to_dict() for design in selected]
        high_precision_designs = [baseline] + selected
        failures = []
        for design in high_precision_designs:
            case_dir = output / "candidates" / design.name
            try:
                candidate = evaluate_candidate(design, case_dir, ccx, timeout)
            except Exception as error:
                candidate = {"status": "failed", "design": design.to_dict(), "error": str(error)}
                case_dir.mkdir(parents=True, exist_ok=True)
                write_json(case_dir / "failure.json", candidate)
                failures.append(design.name)
            report["high_precision"][design.name] = candidate
        recommendable = [
            candidate for candidate in report["high_precision"].values()
            if candidate["status"] == "passed" and candidate["recommendable"]
        ]
        if recommendable:
            recommendable.sort(key=lambda candidate: (
                candidate["design"]["mass_g"],
                -min(item["normalized_margin"] for item in candidate["constraints"].values()),
            ))
            report["recommendation"] = recommendable[0]
        report["negative_result"] = report["recommendation"] is None
        report["summary"] = {
            "screening_evaluations": len(report["screening"]),
            "screening_passed": sum(record["status"] == "passed" for record in report["screening"]),
            "high_precision_candidates": len(report["high_precision"]),
            "high_precision_failures": failures,
            "recommendation_found": report["recommendation"] is not None,
        }
        require(not failures, f"Phase 13 high-precision candidates failed: {failures}")
        require(len(report["high_precision"]) >= 2,
                "Phase 13 WP1 requires baseline and at least one candidate rerun")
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
    parser.add_argument("--output", required=True, type=Path, help="New output directory")
    parser.add_argument("--ccx", help="CalculiX executable override")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--max-high-precision-candidates", type=int, default=None)
    args = parser.parse_args()
    try:
        run(args.output, args.ccx, args.timeout,
            max_high_precision_candidates=args.max_high_precision_candidates)
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 13 WP1 candidate rerun passed: {args.output}")


if __name__ == "__main__":
    main()






