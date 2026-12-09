"""NIST FTC-11 external CAD import and linear-elastic smoke test."""

import argparse
from hashlib import file_digest
import json
import math
from pathlib import Path
import platform
import re
import shutil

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
from .calculix import find_ccx, parse_dat, run_ccx

PROTOCOL_VERSION = "1.1"
CASE_ID = "nist-ftc-11-ap203-geometry-only"
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STEP = ROOT / "examples" / "external" / "nist" / "nist_ftc_11_asme1_rb.stp"
PROVENANCE = ROOT / "examples" / "external" / "nist" / "provenance.json"
PROTOCOL = ROOT / "docs" / "PHASE12_EXTERNAL_CAD_PROTOCOL.md"
EXPECTED_SHA256 = "a5abfea460499dc31bc812aca68917948a117565fea4f5a080e36eb32f39650d"

E = 210_000.0
NU = 0.3
PRESSURE_MPA = 1.0
CHARACTERISTIC_LENGTH_MM = 40.0
MAX_TETRAHEDRA = 120_000
CROSS_SOLVER_TOLERANCE = 1e-5
PLANE_AREA_TOLERANCE = 0.002
CURVED_AREA_TOLERANCE = 0.025
REGIONS = (
    "support", "load", "inner_cylinder", "outer_cylinder",
    "outer_torus", "inner_torus",
)
SURFACE_SIGNATURES = {
    "support": {
        "kind": "plane_z", "coordinate_mm": -1.5,
        "area_mm2": 2312.997591205485,
        "center_mm": [0.0, 0.0, -1.5],
        "bounding_box_mm": [-31.5000001, -31.5000001, -1.5000001,
                            31.5000001, 31.5000001, -1.4999999],
    },
    "load": {
        "kind": "plane_z", "coordinate_mm": 0.425,
        "area_mm2": 1435.988818513567,
        "center_mm": [0.0, 0.0, 0.425],
        "bounding_box_mm": [-28.56146786191842, -28.56146786191842, 0.4249999,
                            28.56146786191842, 28.56146786191842, 0.4250001],
    },
    "inner_cylinder": {
        "kind": "cylinder", "radius_mm": 16.0,
        "area_mm2": 150.79644737230996,
        "center_mm": [0.0, 0.0, -0.75],
        "bounding_box_mm": [-16.0000001, -16.0000001, -1.5000001,
                            16.0000001, 16.0000001, 1e-7],
    },
    "outer_cylinder": {
        "kind": "cylinder", "radius_mm": 31.5,
        "area_mm2": 296.8805057642357,
        "center_mm": [0.0, 0.0, -0.75],
        "bounding_box_mm": [-31.5000001, -31.5000001, -1.5000001,
                            31.5000001, 31.5000001, 1e-7],
    },
    "outer_torus": {
        "kind": "torus", "major_radius_mm": 30.0, "minor_radius_mm": 1.5,
        "area_mm2": 811.0467854465164,
        "center_mm": [0.0, 0.0, 1.0254668490377434],
        "bounding_box_mm": [-34.095354409210415, -34.095354409210415, -1e-7,
                            34.095354409210415, 34.095354409210415, 1.5000001],
    },
    "inner_torus": {
        "kind": "torus", "major_radius_mm": 17.5, "minor_radius_mm": 1.5,
        "area_mm2": 466.7685346743667,
        "center_mm": [0.0, 0.0, 1.0365128143896185],
        "bounding_box_mm": [-20.565451905555488, -20.565451905555488, -1.0650001,
                            20.565451905555488, 20.565451905555488, 1.5000001],
    },
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def write_json(path, payload):
    Path(path).write_text(
        json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )


def relative_difference(actual, expected):
    require(math.isfinite(actual) and math.isfinite(expected) and expected != 0,
            "Relative difference requires finite values and a nonzero reference")
    return float(abs(actual - expected) / abs(expected))


def validate_pressure(pressure):
    require(type(pressure) in (int, float) and math.isfinite(pressure) and pressure > 0,
            "Pressure must be a finite positive number")


def validate_mesh_sizes(global_size, local_size):
    require(type(global_size) in (int, float) and math.isfinite(global_size) and global_size > 0,
            "Global mesh size must be a finite positive number")
    require(type(local_size) in (int, float) and math.isfinite(local_size) and local_size > 0,
            "Local mesh size must be a finite positive number")
    require(local_size < global_size, "Local mesh size must be smaller than global size")


def _match_surface(surfaces, name, signature):
    candidates = [
        surface for surface in surfaces
        if math.isclose(surface["area_mm2"], signature["area_mm2"], rel_tol=1e-6, abs_tol=1e-6)
        and np.allclose(surface["center_mm"], signature["center_mm"], atol=1e-5, rtol=0)
        and np.allclose(surface["bounding_box_mm"], signature["bounding_box_mm"],
                        atol=1e-5, rtol=0)
    ]
    require(len(candidates) == 1,
            f"Semantic region {name} expected one candidate, found {len(candidates)}")
    return candidates[0]


def bind_external_case(analysis, provenance=None):
    provenance = provenance or json.loads(PROVENANCE.read_text(encoding="utf-8"))
    require(analysis["sha256"] == EXPECTED_SHA256, "FTC-11 STEP hash does not match frozen input")
    require(analysis["entity_counts"] == {"solids": 1, "surfaces": 6, "curves": 12, "points": 8},
            f"Unexpected FTC-11 entity counts: {analysis['entity_counts']}")
    require(len(analysis["solids"]) == 1, "FTC-11 must contain exactly one solid")
    reference = provenance["geometry_reference"]
    volume = float(analysis["solids"][0]["volume_mm3"])
    require(math.isclose(volume, reference["volume_mm3"], rel_tol=1e-7),
            "FTC-11 CAD volume does not match frozen reference")
    total_area = sum(float(surface["area_mm2"]) for surface in analysis["surfaces"])
    require(math.isclose(total_area, reference["surface_area_mm2"], rel_tol=1e-7),
            "FTC-11 CAD surface area does not match frozen reference")
    bounds = np.array([surface["bounding_box_mm"] for surface in analysis["surfaces"]])
    actual_bbox = [bounds[:, 0].min(), bounds[:, 1].min(), bounds[:, 2].min(),
                   bounds[:, 3].max(), bounds[:, 4].max(), bounds[:, 5].max()]
    signature_bounds = np.array([
        signature["bounding_box_mm"] for signature in SURFACE_SIGNATURES.values()
    ])
    expected_surface_bbox = [
        signature_bounds[:, 0].min(), signature_bounds[:, 1].min(),
        signature_bounds[:, 2].min(), signature_bounds[:, 3].max(),
        signature_bounds[:, 4].max(), signature_bounds[:, 5].max(),
    ]
    require(np.allclose(actual_bbox, expected_surface_bbox, atol=1e-5, rtol=0),
            "FTC-11 CAD surface bounding box does not match frozen signatures")

    regions = {}
    for name in REGIONS:
        surface = _match_surface(analysis["surfaces"], name, SURFACE_SIGNATURES[name])
        regions[name] = {
            "status": "bound",
            "mapping_type": "one_to_one",
            "selected_tags": [surface["tag"]],
            "cad_area_mm2": float(surface["area_mm2"]),
            "center_mm": surface["center_mm"],
            "bounding_box_mm": surface["bounding_box_mm"],
            "geometry_kind": SURFACE_SIGNATURES[name]["kind"],
            "rule": "frozen_area_center_bbox_signature",
        }
    selected = [tag for region in regions.values() for tag in region["selected_tags"]]
    require(len(selected) == len(set(selected)) == 6
            and set(selected) == {surface["tag"] for surface in analysis["surfaces"]},
            "FTC-11 semantic binding does not cover every CAD surface exactly once")
    return {
        "case_id": CASE_ID,
        "geometry_sha256": analysis["sha256"],
        "cad_volume_mm3": volume,
        "cad_surface_area_mm2": float(total_area),
        "bounding_box_mm": actual_bbox,
        "regions": regions,
        "coverage": {"surface_count": 6, "bound_count": 6, "complete": True},
    }


def _surface_error(points, signature):
    if signature["kind"] == "plane_z":
        return float(np.max(np.abs(points[:, :, 2] - signature["coordinate_mm"])))
    radial = np.hypot(points[:, :, 0], points[:, :, 1])
    if signature["kind"] == "cylinder":
        return float(np.max(np.abs(radial - signature["radius_mm"])))
    require(signature["kind"] == "torus", "Unknown FTC-11 surface signature")
    distance = np.hypot(radial - signature["major_radius_mm"], points[:, :, 2])
    return float(np.max(np.abs(distance - signature["minor_radius_mm"])))


def generate_mesh(step, mesh_path, cad_binding, global_size=1.2, local_size=0.6):
    validate_mesh_sizes(global_size, local_size)
    step = Path(step)
    mesh_path = Path(mesh_path)
    require(digest(step) == cad_binding["geometry_sha256"],
            "STEP hash does not match the CAD binding")
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.NumThreads", 1)
    gmsh.option.setNumber("Mesh.RandomSeed", 1)
    try:
        solid, _ = load_step(step)
        groups = {
            name: list(cad_binding["regions"][name]["selected_tags"])
            for name in REGIONS
        }
        selected = groups["outer_torus"] + groups["inner_torus"]
        settings = MeshSettings(
            global_size_mm=global_size, local_size_mm=local_size,
            transition_distance_mm=2.0, max_tetrahedra=MAX_TETRAHEDRA,
        )
        configure_mesh(settings, solid, selected, (), boundary_groups=groups)
        gmsh.model.mesh.generate(3)
        types, element_groups, _ = gmsh.model.mesh.getElements(3, solid)
        tetra_type = gmsh.model.mesh.getElementType("Tetrahedron", 1)
        require(list(types) == [tetra_type] and len(element_groups[0]) > 0,
                "FTC-11 mesh did not produce first-order tetrahedra")
        elements = element_groups[0]
        determinants = np.asarray(gmsh.model.mesh.getElementQualities(elements, "minDetJac"))
        qualities = np.asarray(gmsh.model.mesh.getElementQualities(elements, "minSICN"))
        require(len(elements) <= MAX_TETRAHEDRA,
                f"FTC-11 mesh has {len(elements)} tetrahedra, above {MAX_TETRAHEDRA}")
        require(np.all(np.isfinite(determinants) & (determinants > 0)),
                "FTC-11 mesh has nonpositive or nonfinite Jacobians")
        require(np.all(np.isfinite(qualities) & (qualities > 0)),
                "FTC-11 mesh has nonpositive or nonfinite SICN")
        gmsh.option.setNumber("Mesh.Binary", 1)
        gmsh.write(str(mesh_path))
        return {
            "tetrahedra": int(len(elements)),
            "min_det_jac": float(determinants.min()),
            "min_sicn": float(qualities.min()),
            "global_size_mm": float(global_size),
            "local_size_mm": float(local_size),
            "refined_surfaces": selected,
        }
    finally:
        gmsh.finalize()


def verify_mesh(mesh_path, cad_binding):
    mesh_path = Path(mesh_path)
    audit = evaluate_step_mesh(mesh_path, boundary_groups=REGIONS)
    require(audit["status"] == "passed", "; ".join(audit["failures"]))
    data = meshio.gmsh.read(mesh_path)
    require(set(data.field_data) == {"solid", *REGIONS},
            f"Unexpected FTC-11 physical groups: {sorted(data.field_data)}")
    tetra = data.cells_dict["tetra"]
    vertices = data.points[tetra]
    jacobian = (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1)
    mesh_volume = float(np.linalg.det(jacobian).sum() / 6.0)
    volume_error = relative_difference(mesh_volume, cad_binding["cad_volume_mm3"])
    require(volume_error <= 0.005, f"FTC-11 mesh volume error is {volume_error:.3%}")

    mesh = skfem.MeshTet(np.ascontiguousarray(data.points.T),
                         np.ascontiguousarray(tetra.T))
    facets = mesh.facets.T
    exterior = {tuple(facets[index]): index for index in mesh.boundary_facets()}
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    binding = {}
    region_metrics = {}
    for name in REGIONS:
        group_id = int(data.field_data[name][0])
        cells = triangles[tags == group_id]
        require(len(cells) > 0, f"Empty FTC-11 mesh group: {name}")
        points = data.points[cells]
        signature = SURFACE_SIGNATURES[name]
        offset = _surface_error(points, signature)
        require(offset < 1e-5, f"FTC-11 mesh group is on the wrong geometry: {name}")
        area = float(np.linalg.norm(
            np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]), axis=1,
        ).sum() / 2.0)
        area_error = relative_difference(area, cad_binding["regions"][name]["cad_area_mm2"])
        tolerance = PLANE_AREA_TOLERANCE if signature["kind"] == "plane_z" else CURVED_AREA_TOLERANCE
        require(area_error <= tolerance, f"FTC-11 mesh area mismatch for {name}: {area_error:.3%}")
        facet_ids = np.array(sorted(exterior[tuple(sorted(cell))] for cell in cells))
        binding[name] = {
            "physical_group": group_id,
            "solver_facets": facet_ids.tolist(),
            "mesh_area_mm2": area,
            "max_vertex_offset_mm": offset,
        }
        region_metrics[name] = {
            "mesh_area_mm2": area,
            "area_relative_error": area_error,
            "max_vertex_offset_mm": offset,
            "triangles": int(len(cells)),
        }
    metrics = {
        "mesh_volume_mm3": mesh_volume,
        "volume_relative_error": volume_error,
        "regions": region_metrics,
    }
    return mesh, binding, audit, metrics


@LinearForm
def unit_z_load(v, w):
    return v[2]


def solve_scikit(mesh, binding):
    element = ElementVector(ElementTetP1())
    basis = Basis(mesh, element)
    load_basis = FacetBasis(mesh, element, facets=binding["load"]["solver_facets"])
    area_weights = asm(unit_z_load, load_basis)
    load = PRESSURE_MPA * area_weights
    expected_force = PRESSURE_MPA * binding["load"]["mesh_area_mm2"]
    require(math.isclose(float(load.sum()), expected_force, rel_tol=1e-7),
            "Incorrect scikit-fem assembled axial force")

    support_nodes = basis.get_dofs(binding["support"]["solver_facets"]).nodal
    fixed = np.unique(np.concatenate([
        support_nodes[axis] for axis in ("u^1", "u^2", "u^3")
    ]))
    lam, mu = lame_parameters(E, NU)
    stiffness = asm(linear_elasticity(lam, mu), basis)
    displacement = solve(*condense(stiffness, load, D=fixed))
    require(np.all(np.isfinite(displacement)), "scikit-fem returned nonfinite displacements")

    residual = stiffness @ displacement - load
    reaction = np.zeros_like(residual)
    reaction[fixed] = residual[fixed]
    applied = load[basis.nodal_dofs].T
    support = reaction[basis.nodal_dofs].T
    total_force = float(load.sum())
    force_error = float(np.linalg.norm((applied + support).sum(axis=0)) / total_force)
    moment_error = float(np.linalg.norm(np.cross(mesh.p.T, applied + support).sum(axis=0))
                         / (total_force * CHARACTERISTIC_LENGTH_MM))
    free_error = float(np.linalg.norm(residual - reaction, ord=np.inf) / total_force)
    require(force_error < 1e-6 and moment_error < 1e-6 and free_error < 1e-8,
            "scikit-fem balance or free-DOF residual failed")

    nodal = displacement[basis.nodal_dofs].T
    result = {
        "solver": "scikit-fem P1 tetrahedra",
        "dofs": int(basis.N),
        "applied_force_n": applied.sum(axis=0).tolist(),
        "reaction_force_n": support.sum(axis=0).tolist(),
        "reaction_force_z_n": float(support.sum(axis=0)[2]),
        "relative_force_residual": force_error,
        "relative_moment_residual": moment_error,
        "relative_free_dof_residual": free_error,
        "load_mean_uz_mm": float(area_weights @ displacement / area_weights.sum()),
        "max_displacement_mm": float(np.linalg.norm(nodal, axis=1).max()),
        "load_area_mm2": binding["load"]["mesh_area_mm2"],
    }
    return result, nodal


def _surface_data(data, name):
    group_id = int(data.field_data[name][0])
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    cells = triangles[tags == group_id]
    require(len(cells) > 0, f"Empty mesh group {name}")
    return cells


def _node_set(data, name):
    return np.unique(_surface_data(data, name).ravel() + 1)


def _consistent_load(data):
    triangles = _surface_data(data, "load")
    vertices = data.points[triangles]
    areas = np.linalg.norm(
        np.cross(vertices[:, 1] - vertices[:, 0], vertices[:, 2] - vertices[:, 0]), axis=1,
    ) / 2.0
    weights = np.zeros(len(data.points))
    np.add.at(weights, triangles.ravel(), np.repeat(areas / 3.0, 3))
    load = PRESSURE_MPA * weights
    require(math.isclose(float(load.sum()), PRESSURE_MPA * float(areas.sum()), rel_tol=1e-7),
            "Incorrect CalculiX assembled axial force")
    return load, float(areas.sum())


def _format_float(value):
    return f"{float(value):.12g}"


def write_calculix_input(data, input_path):
    points = data.points
    tetra = data.cells_dict["tetra"]
    require(len(tetra) > 0, "FTC-11 mesh has no tetrahedra")
    surfaces = {name: _node_set(data, name) for name in REGIONS}
    support = np.unique(np.concatenate([surfaces[name] for name in REGIONS]))
    load, load_area = _consistent_load(data)
    lines = [
        "*HEADING",
        "MeshAgent NIST FTC-11 external CAD linear elasticity smoke test",
        "*NODE, NSET=NALL",
    ]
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
    write_set("SUPPORT", surfaces["support"])
    lines.extend([
        "*MATERIAL, NAME=STEEL",
        "*ELASTIC",
        f"{_format_float(E)}, {_format_float(NU)}",
        "*SOLID SECTION, ELSET=EALL, MATERIAL=STEEL",
        "*BOUNDARY",
        "SUPPORT, 1, 3",
        "*STEP",
        "*STATIC",
        "*CLOAD",
    ])
    for node, force in enumerate(load, start=1):
        if abs(force) > 1e-14:
            lines.append(f"{node}, 3, {_format_float(force)}")
    lines.extend([
        "*NODE PRINT, NSET=NALL",
        "U",
        "*NODE PRINT, NSET=SUPPORT",
        "RF",
        "*EL PRINT, ELSET=EALL",
        "S",
        "*END STEP",
    ])
    Path(input_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "support_nodes": int(len(surfaces["support"])),
        "applied_force_n": float(load.sum()),
        "load_area_mm2": load_area,
        "pressure_mpa": PRESSURE_MPA,
        "constraints": {"SUPPORT": [1, 3]},
    }


def validate_calculix_input(input_path, expected_force):
    lines = Path(input_path).read_text(encoding="utf-8").splitlines()
    upper = [line.strip().upper() for line in lines]
    require("*NODE, NSET=NALL" in upper, "FTC-11 input has no NALL node set")
    require("*ELEMENT, TYPE=C3D4, ELSET=EALL" in upper,
            "FTC-11 input has no C3D4 element set")
    require("*STATIC" in upper, "FTC-11 input has no static step")

    node_sets = {}
    current = None
    for line in upper:
        if line.startswith("*NSET"):
            match = re.search(r"NSET=([^,\s]+)", line)
            require(match is not None, "FTC-11 input has an unnamed node set")
            current = match.group(1)
            node_sets[current] = []
        elif line.startswith("*"):
            current = None
        elif current:
            node_sets[current].extend(int(value) for value in line.split(","))
    for name in (*REGIONS, "SUPPORT"):
        require(node_sets.get(name.upper()), f"Empty FTC-11 node set: {name}")

    elastic_index = upper.index("*ELASTIC")
    elastic = [float(value) for value in lines[elastic_index + 1].split(",")]
    require(len(elastic) == 2 and math.isclose(elastic[0], E, rel_tol=1e-12)
            and math.isclose(elastic[1], NU, rel_tol=1e-12),
            "FTC-11 material/unit mismatch")

    boundary_index = upper.index("*BOUNDARY")
    boundary = []
    for line in lines[boundary_index + 1:]:
        if line.strip().startswith("*"):
            break
        if line.strip():
            boundary.append(line.strip().upper())
    require(boundary == ["SUPPORT, 1, 3"],
            f"FTC-11 underconstraint or invalid boundary mapping: {boundary}")

    cload_index = upper.index("*CLOAD")
    total_load = 0.0
    for line in lines[cload_index + 1:]:
        if line.strip().startswith("*"):
            break
        if not line.strip():
            continue
        node, dof, value = (float(part) for part in line.split(","))
        if int(dof) == 3:
            total_load += value
    require(math.isclose(total_load, expected_force, rel_tol=1e-7),
            f"FTC-11 load mismatch: {total_load} != {expected_force}")

    def has_output(card, value):
        return any(upper[index] == card and index + 1 < len(upper)
                   and upper[index + 1] == value for index in range(len(upper) - 1))

    require(has_output("*NODE PRINT, NSET=NALL", "U"), "FTC-11 input is missing U output")
    require(has_output("*NODE PRINT, NSET=SUPPORT", "RF"), "FTC-11 input is missing RF output")
    require(has_output("*EL PRINT, ELSET=EALL", "S"), "FTC-11 input is missing S output")
    return {
        "node_set_counts": {name: len(node_sets[name.upper()]) for name in (*REGIONS, "SUPPORT")},
        "youngs_modulus_mpa": elastic[0],
        "poisson_ratio": elastic[1],
        "applied_force_n": total_load,
        "constraints": {"SUPPORT": [1, 3]},
    }


def extract_calculix_results(data, dat_path):
    tables = parse_dat(dat_path)
    node_count = len(data.points)
    require(set(tables["displacements"]) == set(range(1, node_count + 1)),
            "CalculiX displacement table does not cover every FTC-11 node")
    displacement = np.array([tables["displacements"][index]
                             for index in range(1, node_count + 1)])
    require(np.all(np.isfinite(displacement)), "CalculiX returned nonfinite displacements")
    load, load_area = _consistent_load(data)
    support_nodes = _node_set(data, "support") - 1
    reaction = np.zeros_like(displacement)
    for node, force in tables["forces"].items():
        if node - 1 in set(support_nodes.tolist()):
            reaction[node - 1] = force
    applied = np.zeros_like(displacement)
    applied[:, 2] = load
    total_force = float(load.sum())
    force_error = float(np.linalg.norm((applied + reaction).sum(axis=0)) / total_force)
    moment_error = float(np.linalg.norm(np.cross(data.points, applied + reaction).sum(axis=0))
                         / (total_force * CHARACTERISTIC_LENGTH_MM))
    require(force_error < 1e-6 and moment_error < 1e-6,
            f"CalculiX FTC-11 balance failed: {force_error}, {moment_error}")
    weights = load / PRESSURE_MPA
    result = {
        "solver": "CalculiX C3D4",
        "dofs": node_count * 3,
        "applied_force_n": applied.sum(axis=0).tolist(),
        "reaction_force_n": reaction.sum(axis=0).tolist(),
        "reaction_force_z_n": float(reaction.sum(axis=0)[2]),
        "relative_force_residual": force_error,
        "relative_moment_residual": moment_error,
        "load_mean_uz_mm": float(weights @ displacement[:, 2] / weights.sum()),
        "max_displacement_mm": float(np.linalg.norm(displacement, axis=1).max()),
        "load_area_mm2": load_area,
    }
    return result, displacement


def solve_calculix(mesh_path, binding, workdir, executable=None, timeout=300):
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    data = meshio.gmsh.read(mesh_path)
    input_path = workdir / "job.inp"
    metadata = write_calculix_input(data, input_path)
    metadata["input_validation"] = validate_calculix_input(
        input_path, metadata["applied_force_n"],
    )
    metadata["mesh_sha256"] = digest(mesh_path)
    metadata["tetrahedra"] = int(len(data.cells_dict["tetra"]))
    dat_path, stdout = run_ccx(input_path, workdir, executable, timeout)
    result, displacement = extract_calculix_results(data, dat_path)
    result["mesh_sha256"] = metadata["mesh_sha256"]
    result["tetrahedra"] = metadata["tetrahedra"]
    write_json(workdir / "result.json", {"metadata": metadata, "result": result})
    return result, metadata, stdout, displacement


def compare_solvers(scikit_result, calculix_result):
    fields = ("load_mean_uz_mm", "max_displacement_mm", "reaction_force_z_n")
    differences = {
        field: relative_difference(float(calculix_result[field]), float(scikit_result[field]))
        for field in fields
    }
    require(max(differences.values()) <= CROSS_SOLVER_TOLERANCE,
            f"FTC-11 cross-solver mismatch: {differences}")
    return {
        "relative_differences": differences,
        "tolerance": CROSS_SOLVER_TOLERANCE,
        "status": "passed",
    }


def binding_negative_cases(analysis):
    import copy

    binding = bind_external_case(analysis)
    load_tag = binding["regions"]["load"]["selected_tags"][0]
    report = {}

    def expect(name, mutate):
        candidate = copy.deepcopy(analysis)
        mutate(candidate)
        try:
            bind_external_case(candidate)
        except ValueError as error:
            report[name] = {"status": "passed", "error": str(error)}
        else:
            report[name] = {"status": "failed", "error": "invalid binding was accepted"}

    expect("wrong_sha256", lambda value: value.update(sha256="0" * 64))
    expect("missing_load_surface", lambda value: value.update(
        surfaces=[surface for surface in value["surfaces"] if surface["tag"] != load_tag],
    ))

    def duplicate_load(value):
        surface = next(item for item in value["surfaces"] if item["tag"] == load_tag)
        value["surfaces"].append({**surface, "tag": max(item["tag"] for item in value["surfaces"]) + 1})

    expect("ambiguous_load_surface", duplicate_load)
    for name, pressure in (("zero_pressure", 0.0), ("negative_pressure", -1.0)):
        try:
            validate_pressure(pressure)
        except ValueError as error:
            report[name] = {"status": "passed", "error": str(error)}
        else:
            report[name] = {"status": "failed", "error": "invalid pressure was accepted"}
    for name, sizes in (("equal_mesh_sizes", (1.0, 1.0)), ("invalid_mesh_size", (0.0, 0.5))):
        try:
            validate_mesh_sizes(*sizes)
        except ValueError as error:
            report[name] = {"status": "passed", "error": str(error)}
        else:
            report[name] = {"status": "failed", "error": "invalid mesh size was accepted"}
    require(all(case["status"] == "passed" for case in report.values()),
            f"FTC-11 negative cases failed: {report}")
    return report


def write_sha256sums(output):
    lines = []
    for path in sorted(Path(output).rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            lines.append(f"{digest(path)}  {path.relative_to(output)}")
    (Path(output) / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(output, source_step=DEFAULT_STEP, ccx=None, timeout=300,
        mesh_size=1.2, local_size=0.6):
    output = Path(output)
    output.mkdir(parents=True)
    validate_mesh_sizes(mesh_size, local_size)
    source_step = Path(source_step)
    require(digest(source_step) == EXPECTED_SHA256, "FTC-11 source STEP hash mismatch")
    step = output / "geometry.step"
    shutil.copyfile(source_step, step)
    require(digest(step) == EXPECTED_SHA256, "FTC-11 copied STEP hash mismatch")

    report = {
        "status": "failed",
        "phase": 12,
        "work_package": "external CAD NIST FTC-11 linear elasticity smoke test",
        "protocol_version": PROTOCOL_VERSION,
        "protocol_sha256": digest(PROTOCOL) if PROTOCOL.is_file() else None,
        "provenance_sha256": digest(PROVENANCE),
        "case_id": CASE_ID,
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "gmsh": gmsh.__version__, "scikit_fem": skfem.__version__,
            "meshio": meshio.__version__, "numpy": np.__version__,
            "ccx": find_ccx(ccx),
        },
        "spec": {
            "units": "N-mm-MPa", "youngs_modulus_mpa": E, "poisson_ratio": NU,
            "pressure_mpa": PRESSURE_MPA, "load_direction": "+z",
            "support": "support all translational DOFs",
            "mesh_size_mm": float(mesh_size), "local_size_mm": float(local_size),
            "max_tetrahedra": MAX_TETRAHEDRA,
            "cross_solver_tolerance": CROSS_SOLVER_TOLERANCE,
        },
    }
    try:
        analysis = analyze_step(step)
        cad_binding = bind_external_case(analysis)
        write_json(output / "geometry.json", analysis)
        write_json(output / "cad-binding.json", cad_binding)

        mesh_path = output / "mesh.msh"
        generation = generate_mesh(step, mesh_path, cad_binding, mesh_size, local_size)
        mesh, mesh_binding, audit, mesh_metrics = verify_mesh(mesh_path, cad_binding)
        write_json(output / "mesh-generation.json", generation)
        write_json(output / "mesh-audit.json", {
            "audit": audit, "mesh_binding": mesh_binding, "metrics": mesh_metrics,
        })

        scikit_result, scikit_displacement = solve_scikit(mesh, mesh_binding)
        scikit_result["mesh_sha256"] = digest(mesh_path)
        scikit_result["tetrahedra"] = generation["tetrahedra"]
        np.save(output / "scikit-displacements.npy", scikit_displacement)
        write_json(output / "scikit-result.json", scikit_result)

        calculix_result, metadata, stdout, calculix_displacement = solve_calculix(
            mesh_path, mesh_binding, output / "calculix", ccx, timeout,
        )
        np.save(output / "calculix" / "displacements.npy", calculix_displacement)
        comparison = compare_solvers(scikit_result, calculix_result)

        invalid_input = output / "calculix" / "invalid-underconstrained.inp"
        invalid_input.write_text(
            (output / "calculix" / "job.inp").read_text(encoding="utf-8").replace(
                "SUPPORT, 1, 3", "",
            ),
            encoding="utf-8",
        )
        try:
            validate_calculix_input(invalid_input, metadata["applied_force_n"])
        except ValueError as error:
            input_negative = {"status": "passed", "error": str(error)}
        else:
            raise ValueError("Underconstrained FTC-11 input was accepted")

        negative = binding_negative_cases(analysis)
        negative["underconstrained_input"] = input_negative
        report.update({
            "status": "passed",
            "step_sha256": digest(step),
            "cad_binding": cad_binding,
            "mesh": {"generation": generation, "metrics": mesh_metrics,
                     "audit_status": audit["status"]},
            "scikit_result": scikit_result,
            "calculix_result": calculix_result,
            "cross_solver": comparison,
            "negative": negative,
            "summary": {
                "semantic_regions": len(REGIONS),
                "tetrahedra": generation["tetrahedra"],
                "negative_cases": len(negative),
                "all_expected_failures_observed": True,
            },
        })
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
    parser.add_argument("--step", type=Path, default=DEFAULT_STEP)
    parser.add_argument("--ccx", help="CalculiX executable override")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--mesh-size", type=float, default=1.2)
    parser.add_argument("--local-size", type=float, default=0.6)
    args = parser.parse_args()
    try:
        run(args.output, args.step, args.ccx, args.timeout, args.mesh_size, args.local_size)
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"NIST FTC-11 external CAD smoke test passed: {args.output}")


if __name__ == "__main__":
    main()




