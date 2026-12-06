"""Full static solves for a symmetric two-hole plate."""

from dataclasses import asdict, dataclass, field
import copy
import math
from pathlib import Path

import gmsh
import meshio
import numpy as np
import skfem
from skfem import Basis, ElementTetP1, ElementVector, FacetBasis, LinearForm, asm, condense, solve

from ..geometry3d import analyze_step
from ..step_evaluator import evaluate_step_mesh
from .static_milestone import (
    E, LENGTH, NU, THICKNESS, TRACTION, WIDTH, digest, require, write_json,
)
from .static_revision import (
    AmbiguousRegionError, RigidFrame, _close, _parallel,
    _plane_candidates, _transform_step_file, build_binding_evidence,
    detect_symmetric_ambiguities, generate_semantic_mesh, resolve_clarification,
    world_mesh_to_local,
)

REGIONS = ("fixed_end", "load_end", "y_min", "y_max", "z_min", "z_max",
           "bore_left", "bore_right")
TARGETS = ("end_mean_ux_mm", "left_annulus_sigma_xx_mpa", "right_annulus_sigma_xx_mpa")


@dataclass(frozen=True)
class SymmetricPlateTemplate:
    radius_mm: float
    length_mm: float = LENGTH
    width_mm: float = WIDTH
    thickness_mm: float = THICKNESS
    frame: RigidFrame = field(default_factory=RigidFrame)
    hole_centers: tuple | None = None

    def __post_init__(self):
        if isinstance(self.frame, dict):
            object.__setattr__(self, "frame", RigidFrame(**self.frame))
        if self.hole_centers is None:
            object.__setattr__(self, "hole_centers", (
                (self.length_mm * 0.3, self.width_mm / 2),
                (self.length_mm * 0.7, self.width_mm / 2),
            ))
        else:
            object.__setattr__(self, "hole_centers", tuple(
                (float(x), float(y)) for x, y in self.hole_centers
            ))

    def validate(self):
        require(2.0 <= self.radius_mm <= 8.0, "Bore radius outside 2-8 mm")
        require(self.length_mm == LENGTH and self.width_mm == WIDTH
                and self.thickness_mm == THICKNESS,
                "Symmetric plate only supports the frozen 40 x 24 x 6 mm plate")
        require(len(self.hole_centers) == 2, "Symmetric plate requires two bore centers")
        (left, right) = self.hole_centers
        require(_close(left[0] + right[0], self.length_mm, 1e-9)
                and _close(left[1], right[1], 1e-9)
                and _close(left[1], self.width_mm / 2, 1e-9),
                "Bore centers must be symmetric about the plate mid-plane")
        for x, y in self.hole_centers:
            require(self.radius_mm < x < self.length_mm - self.radius_mm
                    and self.radius_mm < y < self.width_mm - self.radius_mm,
                    "Bore center is too close to the plate boundary")
        self.frame.validate()

    def to_dict(self):
        return asdict(self)


def expected_symmetric_areas(template):
    cap_area = template.length_mm * template.width_mm - 2 * math.pi * template.radius_mm**2
    areas = {
        "fixed_end": template.width_mm * template.thickness_mm,
        "load_end": template.width_mm * template.thickness_mm,
        "y_min": template.length_mm * template.thickness_mm,
        "y_max": template.length_mm * template.thickness_mm,
        "z_min": cap_area, "z_max": cap_area,
        "bore_left": 2 * math.pi * template.radius_mm * template.thickness_mm,
        "bore_right": 2 * math.pi * template.radius_mm * template.thickness_mm,
    }
    return areas


def create_step(path, template):
    template.validate()
    path = Path(path)
    local_path = path.with_name("symmetric-local.step")
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("symmetric_plate")
        plate = gmsh.model.occ.addBox(
            0.0, 0.0, 0.0, template.length_mm, template.width_mm, template.thickness_mm,
        )
        holes = [
            gmsh.model.occ.addCylinder(
                x, y, -1.0, 0.0, 0.0, template.thickness_mm + 2.0, template.radius_mm,
            )
            for x, y in template.hole_centers
        ]
        gmsh.model.occ.cut([(3, plate)], [(3, hole) for hole in holes])
        gmsh.model.occ.synchronize()
        gmsh.write(str(local_path))
    finally:
        gmsh.finalize()
    return _transform_step_file(local_path, path, template.frame)


def bind_template(analysis, template, manual_selections=None, ambiguous_candidates=False):
    template.validate()
    areas = expected_symmetric_areas(template)
    planes = {
        "fixed_end": (0, 0.0), "load_end": (0, template.length_mm),
        "y_min": (1, 0.0), "y_max": (1, template.width_mm),
        "z_min": (2, 0.0), "z_max": (2, template.thickness_mm),
    }
    rotation = template.frame.matrix()
    translation = np.array(template.frame.translation)
    world_axis = rotation @ np.array([0.0, 0.0, 1.0])
    regions = {}
    for name in REGIONS:
        if name.startswith("bore_"):
            index = 0 if name == "bore_left" else 1
            local_center = np.array([template.hole_centers[index][0],
                                     template.hole_centers[index][1],
                                     template.thickness_mm / 2])
            world_center = rotation @ local_center + translation
            candidates = [
                surface for surface in analysis["surfaces"]
                if surface["type"] == "Cylinder"
                and _parallel(surface.get("axis"), world_axis)
                and math.isclose(surface["area_mm2"], areas[name], rel_tol=1e-6)
                and (ambiguous_candidates
                     or np.linalg.norm(np.array(surface["center_mm"]) - world_center) < 1e-5)
            ]
            if manual_selections and name in manual_selections:
                selected_tag = manual_selections[name]
                require(selected_tag in [candidate["tag"] for candidate in candidates],
                        f"Manual selection {selected_tag} is not a candidate for {name}")
                candidates = [candidate for candidate in candidates if candidate["tag"] == selected_tag]
            normal = None
            cylinder_axis = world_axis
        else:
            candidates, normal, _ = _plane_candidates(
                analysis, template, *planes[name], areas[name],
            )
            cylinder_axis = None
        require(candidates, f"Missing semantic region: {name}")
        total_area = sum(candidate["area_mm2"] for candidate in candidates)
        if not math.isclose(total_area, areas[name], rel_tol=1e-6):
            raise AmbiguousRegionError(name, candidates, total_area, areas[name])
        selected_tags = [candidate["tag"] for candidate in candidates]
        center = np.average([candidate["center_mm"] for candidate in candidates], axis=0,
                            weights=[candidate["area_mm2"] for candidate in candidates])
        regions[name] = {
            "status": "bound",
            "mapping_type": "one_to_one" if len(candidates) == 1 else "one_to_many",
            "candidate_tags": selected_tags, "selected_tags": selected_tags,
            "selected_tag": selected_tags[0] if len(selected_tags) == 1 else None,
            "cad_area_mm2": total_area, "center_mm": center.tolist(),
            "normal": normal.tolist() if normal is not None else None,
            "cylinder_axis": cylinder_axis.tolist() if cylinder_axis is not None else None,
        }
    selected_tags = [tag for region in regions.values() for tag in region["selected_tags"]]
    require(len(selected_tags) == len(set(selected_tags)) == len(analysis["surfaces"])
            and set(selected_tags) == {surface["tag"] for surface in analysis["surfaces"]},
            "Symmetric binding does not cover the CAD boundary exactly once")
    return {
        "template_version": "symmetric-plate-v1",
        "geometry_sha256": analysis["sha256"], "parameters": template.to_dict(),
        "coordinate_frame": template.frame.to_dict(), "regions": regions,
        "coverage": {"surface_count": len(analysis["surfaces"]),
                     "bound_count": len(regions), "mapped_face_count": len(selected_tags),
                     "complete": True},
    }


def generate_mesh(step, world_mesh_path, cad_binding, mesh_size=1.8):
    generate_semantic_mesh(step, world_mesh_path, cad_binding, mesh_size, regions=REGIONS)


def verify_mesh(path, template):
    areas = expected_symmetric_areas(template)
    audit = evaluate_step_mesh(path, boundary_groups=REGIONS)
    require(audit["status"] == "passed", "; ".join(audit["failures"]))
    data = meshio.gmsh.read(path)
    mesh = skfem.MeshTet(np.ascontiguousarray(data.points.T),
                         np.ascontiguousarray(data.cells_dict["tetra"].T))
    faces = mesh.facets.T
    exterior = {tuple(faces[i]): i for i in mesh.boundary_facets()}
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    planes = {
        "fixed_end": (0, 0.0), "load_end": (0, template.length_mm),
        "y_min": (1, 0.0), "y_max": (1, template.width_mm),
        "z_min": (2, 0.0), "z_max": (2, template.thickness_mm),
    }
    binding = {}
    for name in REGIONS:
        group_id = int(data.field_data[name][0])
        cells = triangles[tags == group_id]
        require(len(cells) > 0, f"Empty mesh group {name}")
        points = data.points[cells]
        if name.startswith("bore_"):
            index = 0 if name == "bore_left" else 1
            center = template.hole_centers[index]
            error = np.max(np.abs(np.linalg.norm(points[:, :, :2] - center, axis=2)
                                  - template.radius_mm))
        else:
            axis, coord = planes[name]
            error = np.max(np.abs(points[:, :, axis] - coord))
        area = np.linalg.norm(
            np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]), axis=1,
        ).sum() / 2
        curved = name.startswith("bore_") or name in {"z_min", "z_max"}
        require(error < 2e-6, f"Mesh group on the wrong geometry: {name}")
        require(math.isclose(area, areas[name], rel_tol=0.025 if curved else 1e-7),
                f"Mesh area mismatch for {name}")
        facet_ids = np.array(sorted(exterior[tuple(sorted(cell))] for cell in cells))
        binding[name] = {
            "physical_group": group_id, "solver_facets": facet_ids.tolist(),
            "mesh_area_mm2": float(area), "max_vertex_offset_mm": float(error),
        }
    return mesh, binding, audit


@LinearForm
def _unit_axial_load(v, w):
    return v[0]


def _annulus_stress(mesh, basis, element, displacement, center, radius, band=2.0):
    region = Basis(mesh, element, intorder=5)
    position = region.global_coordinates()
    distance = np.hypot(position[0] - center[0], position[1] - center[1])
    weights = region.dx * ((distance >= radius) & (distance <= radius + band))
    volume = float(weights.sum())
    require(volume > 0, "Annulus integration volume is empty")
    gradient = basis.interpolate(displacement).grad[..., 0]
    lam, mu = E * NU / ((1 + NU) * (1 - 2 * NU)), E / (2 * (1 + NU))
    stress = 2 * mu * gradient[0, 0] + lam * np.trace(gradient, axis1=0, axis2=1)
    return float(stress @ weights.sum(axis=1) / volume), volume


def solve_scikit(mesh, binding, template):
    element = ElementVector(ElementTetP1())
    basis = Basis(mesh, element)
    load_basis = FacetBasis(mesh, element, facets=binding["load_end"]["solver_facets"])
    area_weights = asm(_unit_axial_load, load_basis)
    load = TRACTION * area_weights
    require(math.isclose(float(load.sum()), TRACTION * WIDTH * THICKNESS, rel_tol=1e-7),
            "Incorrect assembled axial force")
    nodes = basis.get_dofs(binding["fixed_end"]["solver_facets"]).nodal
    fixed = np.unique([nodes[axis] for axis in ("u^1", "u^2", "u^3")])
    binding["fixed_end"]["fixed_dofs"] = fixed.tolist()
    binding["fixed_end"]["fixed_components"] = ["u^1", "u^2", "u^3"]
    lam, mu = E * NU / ((1 + NU) * (1 - 2 * NU)), E / (2 * (1 + NU))
    from skfem.models.elasticity import linear_elasticity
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
    require(max(force_error, moment_error) < 1e-6 and free_error < 1e-8,
            "Symmetric static force/moment balance failed")
    result = {
        "solver": "scikit-fem P1 tetrahedra", "dofs": int(basis.N),
        "applied_force_n": float(load.sum()), "reaction_force_n": support.sum(axis=0).tolist(),
        "relative_force_residual": float(force_error),
        "relative_moment_residual": float(moment_error),
        "relative_free_dof_residual": float(free_error),
        "end_mean_ux_mm": float(area_weights @ displacement / area_weights.sum()),
    }
    for name, center in zip(("bore_left", "bore_right"), template.hole_centers):
        stress, volume = _annulus_stress(mesh, basis, element, displacement, center, template.radius_mm)
        prefix = "left" if name == "bore_left" else "right"
        result[f"{prefix}_annulus_sigma_xx_mpa"] = stress
        result[f"{prefix}_annulus_integrated_volume_mm3"] = volume
    return result


def _mesh_surface_nodes(data, name):
    group_id = int(data.field_data[name][0])
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    return np.unique(triangles[tags == group_id].ravel() + 1)


def _write_calculix_input(mesh_path, input_path, template):
    from .calculix import _format_float
    data = meshio.gmsh.read(mesh_path)
    tetra = data.cells_dict["tetra"]
    lines = ["*HEADING", "MeshAgent symmetric two-hole static benchmark", "*NODE, NSET=NALL"]
    lines.extend(f"{i + 1}, {_format_float(x)}, {_format_float(y)}, {_format_float(z)}"
                 for i, (x, y, z) in enumerate(data.points))
    lines.append("*ELEMENT, TYPE=C3D4, ELSET=EALL")
    lines.extend(f"{i + 1}, " + ", ".join(str(int(node) + 1) for node in cell)
                 for i, cell in enumerate(tetra))
    for name in REGIONS:
        nodes = _mesh_surface_nodes(data, name)
        require(len(nodes) > 0, f"Empty mesh group {name}")
        lines.append(f"*NSET, NSET={name.upper()}")
        values = [str(int(node)) for node in nodes]
        lines.extend(", ".join(values[i:i + 16]) for i in range(0, len(values), 16))
    lines.extend([
        "*MATERIAL, NAME=STEEL", "*ELASTIC",
        f"{_format_float(E)}, {_format_float(NU)}",
        "*SOLID SECTION, ELSET=EALL, MATERIAL=STEEL",
        "*BOUNDARY", "FIXED_END, 1, 3", "*STEP", "*STATIC", "*CLOAD",
    ])
    triangles = data.cells_dict["triangle"]
    tags = data.cell_data_dict["gmsh:physical"]["triangle"]
    load_cells = triangles[tags == int(data.field_data["load_end"][0])]
    vertices = data.points[load_cells]
    areas = np.linalg.norm(
        np.cross(vertices[:, 1] - vertices[:, 0], vertices[:, 2] - vertices[:, 0]), axis=1,
    ) / 2
    weights = np.zeros(len(data.points))
    np.add.at(weights, load_cells.ravel(), np.repeat(areas / 3, 3))
    for node, force in enumerate(TRACTION * weights, start=1):
        if abs(force) > 1e-14:
            lines.append(f"{node}, 1, {_format_float(force)}")
    lines.extend([
        "*NODE PRINT, NSET=NALL", "U", "*NODE PRINT, NSET=FIXED_END", "RF",
        "*EL PRINT, ELSET=EALL", "S", "*END STEP",
    ])
    input_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _calculated_annulus_stress(data, stress_by_element, center, radius, band=2.0):
    from skfem.quadrature import get_quadrature_tet
    tetra = data.cells_dict["tetra"]
    vertices = data.points[tetra]
    jacobian = (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1)
    determinant = np.linalg.det(jacobian)
    require(np.all(np.isfinite(determinant) & (determinant > 0)),
            "CalculiX mesh has invalid tetrahedra")
    xi, quadrature_weights = get_quadrature_tet(5)
    barycentric = np.vstack((1 - xi.sum(axis=0), xi))
    locations = vertices.transpose(0, 2, 1) @ barycentric
    distance = np.hypot(locations[:, 0] - center[0], locations[:, 1] - center[1])
    in_annulus = (distance >= radius) & (distance <= radius + band)
    volume = determinant / 6 * (in_annulus @ quadrature_weights)
    stress = np.array([np.mean([row[0] for row in stress_by_element[i + 1]])
                       for i in range(len(tetra))])
    total_volume = float(volume.sum())
    require(total_volume > 0, "CalculiX annulus volume is empty")
    return float(stress @ volume / total_volume), total_volume


def solve_calculix(mesh_path, template, workdir, executable=None, timeout=300):
    from .calculix import _consistent_load, parse_dat, run_ccx
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    input_path = workdir / "job.inp"
    _write_calculix_input(mesh_path, input_path, template)
    dat_path, stdout = run_ccx(input_path, workdir, executable, timeout)
    data = meshio.gmsh.read(mesh_path)
    tables = parse_dat(dat_path)
    node_count = len(data.points)
    require(set(tables["displacements"]) == set(range(1, node_count + 1)),
            "CalculiX displacement table does not cover every node")
    displacement = np.array([tables["displacements"][i] for i in range(1, node_count + 1)])
    load, load_area = _consistent_load(data)
    weights = load / TRACTION
    fixed_nodes = _mesh_surface_nodes(data, "fixed_end") - 1
    reaction = np.zeros_like(displacement)
    for node, force in tables["forces"].items():
        if node - 1 in set(fixed_nodes.tolist()):
            reaction[node - 1] = force
    applied = np.zeros_like(displacement)
    applied[:, 0] = load
    force_error = np.linalg.norm((applied + reaction).sum(axis=0)) / load.sum()
    moment_error = np.linalg.norm(np.cross(data.points, applied + reaction).sum(axis=0))
    moment_error /= load.sum() * LENGTH
    require(force_error < 1e-6 and moment_error < 1e-6,
            "CalculiX symmetric force/moment balance failed")
    result = {
        "solver": "CalculiX C3D4", "dofs": node_count * 3,
        "applied_force_n": float(load.sum()), "reaction_force_n": reaction.sum(axis=0).tolist(),
        "relative_force_residual": float(force_error),
        "relative_moment_residual": float(moment_error),
        "end_mean_ux_mm": float(weights @ displacement[:, 0] / weights.sum()),
        "load_area_mm2": load_area,
    }
    for name, center in zip(("bore_left", "bore_right"), template.hole_centers):
        stress, volume = _calculated_annulus_stress(
            data, tables["stresses"], center, template.radius_mm,
        )
        prefix = "left" if name == "bore_left" else "right"
        result[f"{prefix}_annulus_sigma_xx_mpa"] = stress
        result[f"{prefix}_annulus_integrated_volume_mm3"] = volume
    return result, stdout


def run_design(template, output, executable=None, timeout=300, mesh_size=1.8,
               manual_selections=None, ambiguous_candidates=False):
    template.validate()
    output = Path(output)
    output.mkdir(parents=True)
    task = {
        "task_id": f"symmetric-plate-r{template.radius_mm:g}",
        "template_version": "symmetric-plate-v1",
        "parameters": template.to_dict(), "units": "N-mm-MPa",
        "physics": "linear_elasticity",
        "material": {"youngs_modulus_mpa": E, "poisson_ratio": NU},
        "load": {"type": "uniform_axial_traction", "pressure_mpa": TRACTION,
                 "policy": "constant_pressure"},
        "constraints": {"fixed_end": [1, 2, 3]}, "targets": list(TARGETS),
        "mesh": {"element": "C3D4", "global_size_mm": mesh_size},
    }
    write_json(output / "task.json", task)
    write_json(output / "design.json", template.to_dict())
    step = create_step(output / "geometry.step", template)
    analysis = analyze_step(step)
    write_json(output / "geometry.json", analysis)
    cad_binding = bind_template(
        analysis, template, manual_selections=manual_selections,
        ambiguous_candidates=ambiguous_candidates,
    )
    write_json(output / "cad-binding.json", cad_binding)
    world_mesh = output / "mesh-world.msh"
    generate_mesh(step, world_mesh, cad_binding, mesh_size)
    world_audit = evaluate_step_mesh(world_mesh, boundary_groups=REGIONS)
    require(world_audit["status"] == "passed", "; ".join(world_audit["failures"]))
    local_mesh = output / "mesh.msh"
    world_mesh_to_local(world_mesh, local_mesh, template.frame)
    mesh, mesh_binding, audit = verify_mesh(local_mesh, template)
    scikit_result = solve_scikit(mesh, mesh_binding, template)
    scikit_result["mesh_sha256"] = audit["mesh_sha256"]
    scikit_result["tetrahedra"] = audit["metrics"]["tetrahedra"]
    write_json(output / "scikit-result.json", scikit_result)
    evidence = build_binding_evidence(cad_binding, mesh_binding, regions=REGIONS)
    write_json(output / "binding-evidence.json", evidence)
    calculix_result, _ = solve_calculix(local_mesh, template, output / "calculix",
                                        executable, timeout)
    calculix_result["mesh_sha256"] = audit["mesh_sha256"]
    calculix_result["tetrahedra"] = audit["metrics"]["tetrahedra"]
    write_json(output / "calculix-result.json", calculix_result)
    files = {
        "design": output / "design.json", "geometry": output / "geometry.json",
        "cad_binding": output / "cad-binding.json", "mesh_world": world_mesh,
        "mesh": local_mesh, "binding_evidence": output / "binding-evidence.json",
        "scikit_result": output / "scikit-result.json",
        "calculix_result": output / "calculix-result.json",
    }
    manifest = {
        "template_version": "symmetric-plate-v1", "parameters": template.to_dict(),
        "dependencies": {
            "geometry": ["design"], "cad_binding": ["design", "geometry"],
            "mesh_world": ["geometry", "cad_binding"], "mesh": ["mesh_world", "design"],
            "binding_evidence": ["cad_binding", "mesh"],
            "scikit_result": ["mesh", "task"], "calculix_result": ["mesh", "task"],
        },
        "artifacts": {name: {"sha256": digest(path)} for name, path in files.items()},
    }
    manifest["artifacts"]["task"] = {"sha256": digest(output / "task.json")}
    write_json(output / "manifest.json", manifest)
    return {
        "task": task, "template": template.to_dict(), "geometry": analysis,
        "cad_binding": cad_binding, "binding_evidence": evidence,
        "audit": audit, "world_audit": world_audit,
        "scikit_result": scikit_result, "calculix_result": calculix_result,
        "manifest": manifest,
    }


def run_clarified_design(template, output, executable=None, timeout=300, mesh_size=1.8):
    """Run a symmetric design after explicit human disambiguation of bore tags."""
    output = Path(output)
    output.mkdir(parents=True)
    step = create_step(output / "geometry.step", template)
    analysis = analyze_step(step)
    request = detect_symmetric_ambiguities(analysis, template)
    require(request is not None, "No symmetric ambiguity was detected")
    candidates = sorted(request["candidates"], key=lambda item: item["center_mm"][0])
    left = resolve_clarification(request, candidates[0]["tag"], "human selected the left bore")
    right = resolve_clarification(request, candidates[1]["tag"], "human selected the right bore")
    selections = {"bore_left": left["selected_tag"], "bore_right": right["selected_tag"]}
    result = run_design(template, output / "design", executable, timeout, mesh_size,
                        manual_selections=selections, ambiguous_candidates=True)
    report = {"status": "passed", "request": request,
              "resolutions": {"bore_left": left, "bore_right": right},
              "selections": selections, "design": result}
    write_json(output / "clarification.json", report)
    return report


def feature_disappearance_cases(analysis, template):
    report = {}
    for name in ("bore_left", "bore_right", "load_end", "fixed_end"):
        modified = copy.deepcopy(analysis)
        def matches(surface):
            if name.startswith("bore"):
                center = template.hole_centers[0 if name == "bore_left" else 1]
                return (surface["type"] == "Cylinder"
                        and _close(surface["center_mm"][0], center[0], 1e-5)
                        and _close(surface["center_mm"][1], center[1], 1e-5))
            coordinate = 0.0 if name == "fixed_end" else template.length_mm
            return surface["type"] == "Plane" and _close(surface["center_mm"][0], coordinate, 1e-5)

        tag = next(surface["tag"] for surface in modified["surfaces"] if matches(surface))
        modified["surfaces"] = [surface for surface in modified["surfaces"] if surface["tag"] != tag]
        try:
            bind_template(modified, template)
        except ValueError as error:
            report[name] = {"status": "passed", "error": str(error)}
        else:
            report[name] = {"status": "failed", "error": "missing feature accepted"}
    return report


def compare(before, after):
    parameter_delta = {
        key: after["template"][key] - before["template"][key]
        for key in ("radius_mm", "length_mm", "width_mm", "thickness_mm")
    }
    region_delta = {}
    for name in REGIONS:
        old = before["cad_binding"]["regions"][name]["cad_area_mm2"]
        new = after["cad_binding"]["regions"][name]["cad_area_mm2"]
        region_delta[name] = {"before_mm2": old, "after_mm2": new,
                              "relative_change": (new - old) / old}
    target_delta = {}
    for solver in ("scikit_result", "calculix_result"):
        target_delta[solver] = {}
        for field in TARGETS:
            old = before[solver][field]
            new = after[solver][field]
            target_delta[solver][field] = {
                "before": old, "after": new, "relative_change": (new - old) / old,
            }
    return {"parameter_delta": parameter_delta, "region_area_delta": region_delta,
            "target_delta": target_delta}


def run(output, before_radius=4.0, after_radius=6.0, executable=None, timeout=300,
        mesh_size=1.8, before_frame=None, after_frame=None):
    output = Path(output)
    output.mkdir(parents=True)
    before = run_design(SymmetricPlateTemplate(before_radius, frame=before_frame or RigidFrame()),
                        output / "before", executable, timeout, mesh_size)
    after = run_design(SymmetricPlateTemplate(after_radius, frame=after_frame or RigidFrame()),
                       output / "after", executable, timeout, mesh_size)
    negative = feature_disappearance_cases(after["geometry"], SymmetricPlateTemplate(after_radius))
    require(all(case["status"] == "passed" for case in negative.values()),
            f"Feature disappearance cases failed: {negative}")
    report = {
        "status": "passed", "phase": 9, "scope": "symmetric two-hole plate static revision",
        "template_version": "symmetric-plate-v1",
        "before": {"parameters": before["template"],
                   "scikit_result": before["scikit_result"],
                   "calculix_result": before["calculix_result"]},
        "after": {"parameters": after["template"],
                  "scikit_result": after["scikit_result"],
                  "calculix_result": after["calculix_result"]},
        "comparison": compare(before, after), "negative": negative,
        "summary": {"design_versions": 2, "semantic_regions": len(REGIONS),
                    "negative_cases": len(negative)},
    }
    write_json(output / "report.json", report)
    sums = []
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            sums.append(f"{digest(path)}  {path.relative_to(output)}")
    (output / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    return report


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--before-radius", type=float, default=4.0)
    parser.add_argument("--after-radius", type=float, default=6.0)
    parser.add_argument("--mesh-size", type=float, default=1.8)
    parser.add_argument("--ccx")
    parser.add_argument("--timeout", type=float, default=300)
    args = parser.parse_args()
    try:
        run(args.output, args.before_radius, args.after_radius, args.ccx,
            args.timeout, args.mesh_size)
    except (OSError, ValueError, TimeoutError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Symmetric static comparison passed: {args.output}")


if __name__ == "__main__":
    main()
