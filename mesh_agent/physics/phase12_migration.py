"""Phase 12 cross-backend migration assessment (Gmsh -> Netgen).

Tier 1: semantic binding recovered from Netgen-side OCC face determinants.
Tier 2: WP1 target quantities via scikit-fem elastic_solve on the Netgen mesh.
Tier 3: Phase 13 CalculiX input/extract chain on Netgen-mesh data, cross-checked
against scikit-fem on the same mesh. Protocol: configs/phase12_migration.json.
Runs under the isolated NGSolve venv (netgen.occ required).
"""

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import time

import numpy as np
import skfem

from .phase12_backend_probe import _mesh_arrays, _value, tet_determinants
from .phase13_design import (
    Design,
    crosscheck_scikit,
    extract_calculix_results,
    validate_calculix_input,
    write_calculix_input,
)
from .calculix import find_ccx, run_ccx
from .static_milestone import (
    CENTER,
    LENGTH,
    PLANES,
    THICKNESS,
    WIDTH,
    elastic_solve,
    expected_areas,
    require,
)
from .phase11_reference import write_json

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase12_migration.json"
DEFAULT_STEP = ROOT / "artifacts" / "phase11" / "v1" / "plate-r4" / "geometry.step"
RADIUS_MM = 4.0
THICKNESS_MM = 6.0
MAXH_MM = 2.6
WP1_REFERENCE = {
    "end_mean_ux_mm": 0.0022245786372793275,
    "annulus_mean_sigma_xx_mpa": 11.284637954864273,
}
TARGETS = ("end_mean_ux_mm", "annulus_mean_sigma_xx_mpa")


def classify_faces(face_records, expected):
    """Map Netgen face records to semantic regions (pure, testable).

    Planar faces: dominant normal axis + centre on the named plane + area
    match (1e-6). Bore: non-constant normal + centre on the hole axis +
    area match. Exactly one candidate per region and no unassigned face.
    """
    errors = []
    candidates = {name: [] for name in expected}
    for index, record in enumerate(face_records):
        center = np.asarray(record["center_mm"], dtype=float)
        area = float(record["area_mm2"])
        variation = float(record["normal_variation"])
        mean_normal = np.asarray(record["normal_mean"], dtype=float)
        matched = []
        if variation > 0.1:
            if (abs(center[0] - CENTER[0]) <= 1e-6
                    and abs(center[1] - CENTER[1]) <= 1e-6
                    and abs(area - expected["bore"]) / expected["bore"] <= 1e-6):
                matched.append("bore")
        else:
            axis = int(np.argmax(np.abs(mean_normal)))
            for name, (plane_axis, coordinate) in PLANES.items():
                if name == "bore":
                    continue
                if plane_axis != axis:
                    continue
                if abs(center[plane_axis] - coordinate) > 1e-6:
                    continue
                if abs(area - expected[name]) / expected[name] > 1e-6:
                    continue
                matched.append(name)
        if len(matched) != 1:
            errors.append(f"face {index}: {len(matched)} region candidates {matched}")
        else:
            candidates[matched[0]].append(index)
    mapping = {}
    for region, indices in candidates.items():
        if len(indices) != 1:
            errors.append(f"region {region}: {len(indices)} candidate faces {indices}")
        else:
            mapping[region] = indices[0]
    if len(mapping) != len(expected):
        errors.append(f"incomplete mapping: {sorted(mapping)}")
    return mapping, errors


def evaluate_tier2(netgen_targets, gmsh_targets, reference=WP1_REFERENCE,
                   same_size_gate=0.03, reference_gate=0.10):
    checks = {}
    diffs = {}
    for target in TARGETS:
        same_size = abs(netgen_targets[target] - gmsh_targets[target]) / abs(gmsh_targets[target])
        versus_reference = abs(netgen_targets[target] - reference[target]) / abs(reference[target])
        diffs[target] = {
            "relative_diff_vs_gmsh_uniform": same_size,
            "relative_diff_vs_wp1_reference": versus_reference,
        }
        checks[f"{target}_same_size"] = same_size <= same_size_gate
        checks[f"{target}_vs_reference"] = versus_reference <= reference_gate
    return {"passed": all(checks.values()), "checks": checks, "diffs": diffs}


def _vec_components(vector):
    values = []
    for accessor in ("x", "y", "z"):
        value = getattr(vector, accessor)
        values.append(float(value() if callable(value) else value))
    return np.asarray(values, dtype=float)


def _surface_normal(surface, u, v):
    _, du, dv = surface.D1(u, v)
    normal = np.cross(_vec_components(du), _vec_components(dv))
    norm = float(np.linalg.norm(normal))
    require(norm > 0, "Degenerate surface derivative in Netgen face")
    return normal / norm


def _face_records(geo):
    records = []
    for face in geo.faces:
        surface = _value(face, "surf")
        normals = [
            _surface_normal(surface, u, v)
            for u, v in ((0.5, 0.5), (0.5, 0.8), (0.2, 0.5))
        ]
        variation = max(
            float(np.linalg.norm(normals[0] - normals[1])),
            float(np.linalg.norm(normals[0] - normals[2])),
        )
        records.append({
            "center_mm": [float(v) for v in _value(face, "center")],
            "area_mm2": float(_value(face, "mass")),
            "normal_mean": [float(v) for v in np.mean(normals, axis=0)],
            "normal_variation": variation,
        })
    return records


def _netgen_mesh(step_path, mapping, face_records):
    from netgen.occ import OCCGeometry, Sew, Solid

    geo = OCCGeometry(str(step_path))
    solids = list(geo.solids)
    require(len(solids) == 1, "Expected one solid in frozen STEP")
    solid_faces = list(solids[0].faces)
    require(len(solid_faces) == len(face_records), "Face count mismatch on reimport")
    # geo.faces order equals solid.faces order for this case (verified by centre match).
    tagged = []
    for index, face in enumerate(solid_faces):
        center = [float(v) for v in _value(face, "center")]
        require(
            np.allclose(center, face_records[index]["center_mm"], atol=1e-9),
            "Face order changed between imports",
        )
        region = next(name for name, idx in mapping.items() if idx == index)
        tagged.append(face.bc(region))
    rebuilt = OCCGeometry(Solid(Sew(tagged)))
    started = time.perf_counter()
    mesh = rebuilt.GenerateMesh(maxh=MAXH_MM)
    wall = time.perf_counter() - started
    return mesh, wall


def _skfem_binding(mesh_arrays, bc_names):
    coordinates, tets, tris, bc_indices, names_by_index = mesh_arrays
    skfem_mesh = skfem.MeshTet(
        np.ascontiguousarray(coordinates.T), np.ascontiguousarray(tets.T)
    )
    facets = np.asarray(skfem_mesh.facets).T
    exterior = {tuple(facets[i]): i for i in skfem_mesh.boundary_facets()}
    binding = {}
    for index, name in names_by_index.items():
        cells = tris[bc_indices == index]
        facet_ids = np.array(
            sorted({exterior[tuple(sorted(int(n) for n in cell))] for cell in cells}),
            dtype=int,
        )
        binding[name] = {"solver_facets": facet_ids}
    return skfem_mesh, binding


def _meshio_data(coordinates, tets, tris, bc_indices, names_by_index):
    import meshio

    region_tags = {}
    tags_tri = np.empty(len(tris), dtype=int)
    next_tag = 2
    for index, name in sorted(names_by_index.items(), key=lambda kv: kv[1]):
        region_tags[name] = next_tag
        tags_tri[bc_indices == index] = next_tag
        next_tag += 1
    field_data = {"solid": np.array([1, 3])}
    for name, tag in region_tags.items():
        field_data[name] = np.array([tag, 2])
    tags_tet = np.ones(len(tets), dtype=int)
    tets_arr = np.asarray(tets)
    determinants = tet_determinants(coordinates, tets_arr)
    if np.median(determinants) < 0:
        # Netgen orients tetrahedra opposite to CalculiX C3D4 convention;
        # swapping two nodes per tet flips the Jacobian sign.
        tets_arr = tets_arr[:, [0, 2, 1, 3]]
    return meshio.Mesh(
        points=np.asarray(coordinates, dtype=float),
        cells=[("tetra", tets_arr), ("triangle", np.asarray(tris))],
        cell_data={"gmsh:physical": [tags_tet, tags_tri]},
        field_data=field_data,
    )


def run_migration(step_path=DEFAULT_STEP, output=None, gmsh_reference_path=None):
    from netgen.occ import OCCGeometry

    step_path = Path(step_path)
    require(step_path.is_file(), f"Frozen STEP case missing: {step_path}")
    gmsh_reference = json.loads(Path(gmsh_reference_path).read_text(encoding="utf-8"))
    gmsh_targets = gmsh_reference["targets"]
    expected = expected_areas(RADIUS_MM)
    report = {
        "status": "failed",
        "backend": "NGSolve/netgen-mesher (isolated venv) -> scikit-fem/CalculiX chain",
        "versions": {},
        "environment": {"platform": platform.platform(),
                        "python": platform.python_version()},
        "step_sha256": hashlib.sha256(step_path.read_bytes()).hexdigest(),
        "tiers": {},
    }
    for package in ("ngsolve", "netgen-mesher", "netgen-occt"):
        try:
            metadata = importlib.metadata.metadata(package)
            report["versions"][package] = {
                "version": metadata["Version"],
                "license_expression": metadata.get("License-Expression"),
            }
        except importlib.metadata.PackageNotFoundError:
            report["versions"][package] = None

    # Tier 1: binding from Netgen-side determinants.
    geo = OCCGeometry(str(step_path))
    face_records = _face_records(geo)
    mapping, errors = classify_faces(face_records, expected)
    report["tiers"]["T1_binding"] = {
        "passed": not errors,
        "mapping_region_to_face_index": mapping,
        "errors": errors,
        "face_records": face_records,
    }
    require(not errors, f"Tier 1 binding failed: {errors}")

    # Tier 2: targets on the Netgen mesh via elastic_solve.
    mesh, wall = _netgen_mesh(step_path, mapping, face_records)
    arrays = _mesh_arrays(mesh)
    coordinates, tets, tris, bc_indices, names_by_index = arrays
    skfem_mesh, binding = _skfem_binding(arrays, bc_names=names_by_index)
    elastic = elastic_solve(skfem_mesh, binding, RADIUS_MM)
    netgen_targets = {name: float(elastic[name]) for name in TARGETS}
    tier2 = evaluate_tier2(netgen_targets, gmsh_targets)
    report["tiers"]["T2_targets"] = {
        **tier2,
        "netgen_targets": netgen_targets,
        "gmsh_uniform_targets": gmsh_targets,
        "wp1_reference": WP1_REFERENCE,
        "tetrahedra": int(len(tets)),
        "generation_wall_time_s": wall,
        "elastic_solve": elastic,
    }

    # Tier 3: CalculiX chain on in-memory meshio data from the Netgen mesh.
    design = Design(RADIUS_MM, THICKNESS_MM)
    data = _meshio_data(coordinates, tets, tris, bc_indices, names_by_index)
    tier3 = {"passed": False}
    if output is not None:
        workdir = Path(output) / "calculix"
        workdir.mkdir(parents=True, exist_ok=True)
        input_path = workdir / "job.inp"
        metadata = write_calculix_input(data, design, input_path)
        validation = validate_calculix_input(input_path, metadata["applied_force_n"])
        dat_path, _ = run_ccx(input_path, workdir, find_ccx(None), 600)
        ccx_result, diagnostics = extract_calculix_results(data, design, dat_path)
        crossed = crosscheck_scikit(skfem_mesh, binding, design, ccx_result)
        tier3 = {
            "passed": crossed["status"] == "passed",
            "relative_differences": crossed["relative_differences"],
            "tolerance": crossed["tolerance"],
            "ccx_targets": {
                "end_mean_ux_mm": ccx_result["end_mean_ux_mm"],
                "annulus_mean_sigma_xx_mpa": diagnostics["stress_n12_mpa"],
            },
            "integration_gates": diagnostics["gates"],
            "input_validation": validation,
        }
    report["tiers"]["T3_calculix_chain"] = tier3
    report["gates"] = {
        "T1_binding_pass": report["tiers"]["T1_binding"]["passed"],
        "T2_targets_pass": tier2["passed"],
        "T3_calculix_pass": tier3["passed"],
    }
    report["status"] = "passed" if all(report["gates"].values()) else "failed"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--step", type=Path, default=DEFAULT_STEP)
    parser.add_argument("--gmsh-reference", type=Path)
    args = parser.parse_args()
    output = args.output
    if output.exists() and (output / "report.json").exists():
        parser.exit(1, f"Output already contains report.json: {output}\n")
    output.mkdir(parents=True, exist_ok=True)
    gmsh_reference = args.gmsh_reference or (output / "gmsh-reference-targets.json")
    try:
        report = run_migration(args.step, output, gmsh_reference)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    write_json(output / "report.json", report)
    print(json.dumps({
        "status": report["status"],
        "gates": report["gates"],
        "T1_mapping": report["tiers"]["T1_binding"]["mapping_region_to_face_index"],
        "T2": report["tiers"]["T2_targets"]["diffs"],
        "T3_diffs": report["tiers"]["T3_calculix_chain"].get("relative_differences"),
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
