"""Cross-check the archived static benchmark with direct tetrahedron assembly."""

import argparse
import json
import math
from pathlib import Path

import gmsh
import meshio
import numpy as np
import scipy
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve
from skfem.quadrature import get_quadrature_tet

from .static_milestone import (
    BAND, CASES, CENTER, E, GEOMETRY_TOL, LENGTH, NU, PLATE_CHANGE_TOL, THICKNESS,
    TRACTION, WIDTH, digest, generate_mesh, require, verified_mesh, write_json,
)

REFERENCE_SIZE_MM = 0.85
SAME_MESH_TOL = 1e-7


def solve_reference(path, radius, *, length_scale=1.0):
    """Solve using direct P1 assembly, geometric face selection and SI or mm units."""
    data = meshio.gmsh.read(path)
    points = data.points * length_scale
    tetra = data.cells_dict["tetra"]
    triangles = data.cells_dict["triangle"]
    vertices = points[tetra]
    jacobian = (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1)
    determinant = np.linalg.det(jacobian)
    require(np.all(np.isfinite(determinant) & (determinant > 0)),
            "Reference mesh has invalid tetrahedra")

    inverse = np.linalg.inv(jacobian)
    gradient = np.concatenate((-inverse.sum(axis=1, keepdims=True), inverse), axis=1)
    # Engineering strains [xx, yy, zz, xy, yz, zx], with three displacement DOFs per vertex.
    strain_matrix = np.zeros((len(tetra), 6, 4, 3))
    for axis in range(3):
        strain_matrix[:, axis, :, axis] = gradient[:, :, axis]
    for index, (a, b) in enumerate(((0, 1), (1, 2), (2, 0)), start=3):
        strain_matrix[:, index, :, a] = gradient[:, :, b]
        strain_matrix[:, index, :, b] = gradient[:, :, a]
    strain_matrix = strain_matrix.reshape(-1, 6, 12)

    modulus = E / length_scale**2
    shear = modulus / (2 * (1 + NU))
    lame = modulus * NU / ((1 + NU) * (1 - 2 * NU))
    constitutive = np.diag([2 * shear] * 3 + [shear] * 3)
    constitutive[:3, :3] += lame
    cell_stiffness = (strain_matrix.transpose(0, 2, 1) @ constitutive @ strain_matrix)
    cell_stiffness *= determinant[:, None, None] / 6
    dofs = (3 * tetra[:, :, None] + np.arange(3)).reshape(-1, 12)
    ndof = 3 * len(points)
    matrix = coo_matrix(
        (cell_stiffness.ravel(), (dofs.repeat(12, axis=1).ravel(), np.tile(dofs, (1, 12)).ravel())),
        shape=(ndof, ndof),
    ).tocsr()

    on_load_end = np.all(
        np.abs(points[triangles, 0] - LENGTH * length_scale) <= GEOMETRY_TOL * length_scale,
        axis=1,
    )
    loaded = triangles[on_load_end]
    face = points[loaded]
    area = np.linalg.norm(np.cross(face[:, 1] - face[:, 0], face[:, 2] - face[:, 0]), axis=1) / 2
    require(math.isclose(area.sum(), WIDTH * THICKNESS * length_scale**2, rel_tol=1e-7),
            "Reference load face area is incorrect")
    area_per_node = np.zeros(len(points))
    np.add.at(area_per_node, loaded.ravel(), np.repeat(area / 3, 3))
    load = np.zeros(ndof)
    load[::3] = TRACTION / length_scale**2 * area_per_node

    fixed = np.zeros((len(points), 3), dtype=bool)
    zero_planes = abs(points) <= GEOMETRY_TOL * length_scale
    if radius:
        fixed[zero_planes[:, 0], :] = True
    else:
        fixed = zero_planes
    free = ~fixed.ravel()
    displacement = np.zeros(ndof)
    displacement[free] = spsolve(matrix[free][:, free], load[free])
    require(np.all(np.isfinite(displacement)), "Reference solution is nonfinite")
    residual = matrix @ displacement - load
    require(np.max(abs(residual[free])) < load.sum() * 1e-8, "Reference free DOF residual failed")
    reaction = residual.copy()
    reaction[free] = 0.0
    reaction = reaction.reshape(-1, 3).sum(axis=0)
    require(np.linalg.norm(reaction + [load.sum(), 0, 0]) < load.sum() * 1e-8,
            "Reference force balance failed")

    result = {
        "end_mean_ux_mm": float(area_per_node @ displacement[::3] / area.sum() / length_scale),
        "applied_force_n": float(load.sum()),
        "reaction_force_n": reaction.tolist(),
        "tetrahedra": len(tetra),
    }
    if radius:
        xi, quadrature_weights = get_quadrature_tet(5)
        barycentric = np.vstack((1 - xi.sum(axis=0), xi))
        locations_mm = (vertices.transpose(0, 2, 1) @ barycentric) / length_scale
        distance = np.hypot(locations_mm[:, 0, :] - CENTER[0], locations_mm[:, 1, :] - CENTER[1])
        in_annulus = (distance >= radius) & (distance <= radius + BAND)
        volume_mm3 = determinant / length_scale**3 * (in_annulus @ quadrature_weights)
        strain = np.einsum("esi,ei->es", strain_matrix, displacement[dofs])
        stress_mpa = strain @ constitutive[0] * length_scale**2
        result["annulus_integrated_volume_mm3"] = float(volume_mm3.sum())
        result["annulus_mean_sigma_xx_mpa"] = float(stress_mpa @ volume_mm3 / volume_mm3.sum())
    return result


def compare(result, expected, fields):
    return {key: float(abs(result[key] - expected[key]) / abs(expected[key])) for key in fields}


def verify_archive(archive, output):
    source = archive / "report.json"
    original = json.loads(source.read_text(encoding="utf-8"))
    require(original["status"] == "passed" and original["spec"]["radii_mm"] == CASES,
            "Expected a passing static benchmark archive with the benchmark geometries")
    output.mkdir(parents=True)
    report = {
        "status": "failed", "source_report_sha256": digest(source),
        "method": "Direct P1 tetrahedron strain matrix and SciPy sparse solve",
        "scipy_version": scipy.__version__, "gmsh_version": gmsh.__version__,
        "same_mesh_and_units_relative_tolerance": SAME_MESH_TOL,
        "reference_global_size_mm": REFERENCE_SIZE_MM, "cases": {},
    }
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.RandomSeed", 1)
        for name, radius in CASES.items():
            archived = original["cases"][name]
            step = archive / name / "geometry.step"
            level = "fine" if radius else "coarse"
            mesh_path = archive / name / f"{level}.msh"
            expected = archived["levels"][level]
            require(digest(step) == archived["step_sha256"], f"Invalid archived STEP hash for {name}")
            require(digest(mesh_path) == expected["mesh_sha256"], f"Invalid archived mesh hash for {name}")
            fields = tuple(PLATE_CHANGE_TOL) if radius else ("end_mean_ux_mm",)
            native = solve_reference(mesh_path, radius)
            si = solve_reference(mesh_path, radius, length_scale=0.001)
            same_mesh = compare(native, expected, fields)
            units = compare(si, native, fields + ("applied_force_n",))
            require(max(same_mesh.values()) < SAME_MESH_TOL, f"Independent solver mismatch for {name}")
            require(max(units.values()) < SAME_MESH_TOL, f"SI unit conversion mismatch for {name}")
            require(np.allclose(si["reaction_force_n"], native["reaction_force_n"],
                                rtol=SAME_MESH_TOL, atol=1e-7), f"Reaction mismatch in SI for {name}")
            case = {
                "archived_mesh_sha256": expected["mesh_sha256"], "reference_n_mm_mpa": native,
                "reference_n_m_pa_converted": si, "relative_difference_vs_scikit_fem": same_mesh,
                "relative_difference_between_units": units,
            }
            report["cases"][name] = case
            if radius:
                finer = output / f"{name}-reference.msh"
                generate_mesh(step, finer, radius, REFERENCE_SIZE_MM)
                _, _, audit = verified_mesh(finer, radius)
                reference = solve_reference(finer, radius)
                require(reference["tetrahedra"] > native["tetrahedra"], f"Reference must be finer: {name}")
                change = compare(expected, reference, fields)
                case.update(finer_reference=reference, finer_reference_mesh_sha256=audit["mesh_sha256"],
                            archived_vs_finer_relative_difference=change)
                require(all(change[key] < PLATE_CHANGE_TOL[key] for key in fields),
                        f"Archived plate differs from finer reference above the benchmark limit: {name}")
            else:
                exact = TRACTION * LENGTH / E
                require(math.isclose(native["end_mean_ux_mm"], exact, rel_tol=SAME_MESH_TOL),
                        "Reference bar fails the analytic displacement check")

        report["finer_delta_r6_minus_r4"] = {
            key: report["cases"]["plate-r6"]["finer_reference"][key]
            - report["cases"]["plate-r4"]["finer_reference"][key]
            for key in PLATE_CHANGE_TOL
        }
        report["status"] = "passed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        gmsh.finalize()
        write_json(output / "report.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        verify_archive(args.archive, args.output)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
