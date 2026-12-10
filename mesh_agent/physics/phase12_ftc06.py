"""Tier B: NIST FTC-06 admission + dual-backend (Gmsh/Netgen) smoke chain.

Frozen semantics (configs/phase12_remaining2.json): support = y=0 plane face,
load = z=0 top plane face with +z pressure (numerical smoke definition, as
with FTC-11). Gmsh chain: uniform mesh -> binding -> scikit + CalculiX.
Netgen chain: signature classification -> BC-tagged mesh -> same solvers.
"""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import time

import gmsh
import meshio
import numpy as np
import skfem

from .calculix import find_ccx, run_ccx
from ..geometry3d import analyze_step
from .phase11_reference import require, write_json, write_sha256sums
from .phase12_backend_probe import _mesh_arrays, tet_determinants, triangle_areas
from .phase12_external import (
    E,
    NU,
    PRESSURE_MPA,
    _consistent_load,
    _node_set,
    extract_calculix_results,
    solve_scikit,
)
from .phase12_migration import _face_records, _skfem_binding
from .phase12_remaining import _face_bbox, _generate_netgen
from ..step_mesher import load_step

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "phase12_remaining2.json"
STEP_PATH = ROOT / "examples" / "external" / "nist" / "nist_ftc_06_asme1_rd.stp"
PROVENANCE_PATH = ROOT / "examples" / "external" / "nist" / "provenance-ftc06.json"
MESH_SIZE_MM = 10.0
TARGETS = ("load_mean_uz_mm", "max_displacement_mm")


def load_signatures(config):
    if "tierB_ftc06_admission" not in config:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    semantics = config["tierB_ftc06_admission"]["semantics_frozen"]
    signatures = {}
    for name in ("support", "load"):
        item = semantics[name]
        signatures[name] = {
            "cad_area_mm2": float(item["area_mm2"]),
            "center_mm": [float(v) for v in item["center_mm"]],
            "bounding_box_mm": [float(v) for v in item["bounding_box_mm"]],
            "geometry_kind": "plane_z",
        }
    return signatures


def classify_support_load(face_records, signatures):
    """Match support/load signatures; other faces are unclassified (pure)."""
    mapping = {}
    errors = []
    for name, signature in signatures.items():
        hits = []
        for index, record in enumerate(face_records):
            center = np.asarray(record["center_mm"], dtype=float)
            bbox = np.asarray(record["bounding_box"], dtype=float)
            if (abs(record["area_mm2"] - signature["cad_area_mm2"])
                    / signature["cad_area_mm2"] > 1e-6):
                continue
            if not np.all(np.abs(center - np.asarray(signature["center_mm"])) <= 1e-6):
                continue
            if not np.all(np.abs(bbox - np.asarray(signature["bounding_box_mm"])) <= 1e-4):
                continue
            if record["normal_variation"] > 0.1:
                continue
            hits.append(index)
        if len(hits) != 1:
            errors.append(f"region {name}: {len(hits)} candidate faces {hits}")
        else:
            mapping[name] = hits[0]
    require(not errors, f"FTC-06 signature classification failed: {errors}")
    return mapping


def _free_load(data):
    """Consistent load with constrained (support) nodes removed.

    CalculiX ignores CLOAD entries on constrained DOFs; the FTC-06 support
    (y=0) and load (z=0) faces intersect along an edge, so loads on shared
    nodes must be excluded from the deck and from balance checks (scikit
    condense handles this implicitly; ccx decks must do it explicitly).
    """
    load, load_area = _consistent_load(data)
    support_nodes = _node_set(data, "support") - 1
    free_load = np.array(load, dtype=float)
    free_load[support_nodes] = 0.0
    return free_load, load_area, support_nodes


def write_ccx_input(data, input_path):
    """Phase 12 ccx writer restricted to support/load node sets."""
    points = data.points
    tetra = data.cells_dict["tetra"]
    require(len(tetra) > 0, "FTC-06 mesh has no tetrahedra")
    surfaces = {name: _node_set(data, name) for name in ("support", "load")}
    load, load_area, _support = _free_load(data)

    def fmt(value):
        return f"{float(value):.12g}"

    lines = ["*HEADING", "MeshAgent NIST FTC-06 external CAD smoke test",
             "*NODE, NSET=NALL"]
    lines.extend(f"{i + 1}, {fmt(x)}, {fmt(y)}, {fmt(z)}"
                 for i, (x, y, z) in enumerate(points))
    lines.extend(["*ELEMENT, TYPE=C3D4, ELSET=EALL"])
    lines.extend(f"{i + 1}, " + ", ".join(str(int(n) + 1) for n in cell)
                 for i, cell in enumerate(tetra))

    def write_set(name, nodes):
        lines.append(f"*NSET, NSET={name.upper()}")
        values = [str(int(n)) for n in nodes]
        lines.extend(", ".join(values[i:i + 16]) for i in range(0, len(values), 16))

    for name, nodes in surfaces.items():
        write_set(name, nodes)
    lines.extend([
        "*MATERIAL, NAME=STEEL", "*ELASTIC", f"{fmt(E)}, {fmt(NU)}",
        "*SOLID SECTION, ELSET=EALL, MATERIAL=STEEL",
        "*BOUNDARY", "SUPPORT, 1, 3", "*STEP", "*STATIC", "*CLOAD",
    ])
    for node, force in enumerate(load, start=1):
        if abs(force) > 1e-14:
            lines.append(f"{node}, 3, {fmt(force)}")
    lines.extend([
        "*NODE PRINT, NSET=NALL", "U",
        "*NODE PRINT, NSET=SUPPORT", "RF",
        "*EL PRINT, ELSET=EALL", "S", "*END STEP",
    ])
    Path(input_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"applied_force_n": float(load.sum()), "load_area_mm2": load_area,
            "support_nodes": int(len(surfaces["support"]))}


def validate_ccx_input(input_path, expected_force):
    lines = Path(input_path).read_text(encoding="utf-8").splitlines()
    upper = [line.strip().upper() for line in lines]
    require("*ELEMENT, TYPE=C3D4, ELSET=EALL" in upper, "Missing C3D4 element set")
    require("*STATIC" in upper, "Missing static step")
    cload = upper.index("*CLOAD")
    total = 0.0
    for line in lines[cload + 1:]:
        if line.strip().startswith("*"):
            break
        if line.strip():
            node, dof, value = (float(p) for p in line.split(","))
            if int(dof) == 3:
                total += value
    import math
    require(math.isclose(total, expected_force, rel_tol=1e-7),
            f"FTC-06 load mismatch: {total} != {expected_force}")
    return {"applied_force_n": total}


def _binding_from_groups(coordinates, tets, tris, bc_indices, names_by_index):
    arrays = (coordinates, tets, tris, bc_indices, names_by_index)
    skfem_mesh, binding = _skfem_binding(arrays, bc_names=names_by_index)
    areas = triangle_areas(coordinates, tris)
    for index, name in names_by_index.items():
        if name in ("support", "load"):
            binding[name]["mesh_area_mm2"] = float(areas[bc_indices == index].sum())
    return skfem_mesh, binding


def _extract_ccx_results(data, dat_path):
    """FTC-06 ccx extraction with balance against the free (unconstrained) load."""
    from .calculix import parse_dat

    tables = parse_dat(dat_path)
    node_count = len(data.points)
    require(set(tables["displacements"]) == set(range(1, node_count + 1)),
            "CalculiX displacement table does not cover every FTC-06 node")
    displacement = np.array([tables["displacements"][i] for i in range(1, node_count + 1)])
    full_load, load_area = _consistent_load(data)
    free_load, _, support_nodes = _free_load(data)
    reaction = np.zeros_like(displacement)
    support_set = set(int(n) for n in support_nodes)
    for node, force in tables["forces"].items():
        if node - 1 in support_set:
            reaction[node - 1] = force
    applied = np.zeros_like(displacement)
    applied[:, 2] = free_load
    total_force = float(free_load.sum())
    force_error = float(np.linalg.norm((applied + reaction).sum(axis=0)) / total_force)
    moment_error = float(
        np.linalg.norm(np.cross(data.points, applied + reaction).sum(axis=0))
        / (total_force * 40.0)
    )
    require(force_error < 1e-6 and moment_error < 1e-6,
            f"FTC-06 CalculiX balance failed: {force_error}, {moment_error}")
    weights = full_load / PRESSURE_MPA
    result = {
        "solver": "CalculiX C3D4",
        "dofs": node_count * 3,
        "applied_force_n": float(applied.sum()),
        "reaction_force_z_n": float(reaction.sum(axis=0)[2]),
        "relative_force_residual": force_error,
        "relative_moment_residual": moment_error,
        "load_mean_uz_mm": float(weights @ displacement[:, 2] / weights.sum()),
        "max_displacement_mm": float(np.linalg.norm(displacement, axis=1).max()),
        "load_area_mm2": load_area,
        "constrained_load_nodes_excluded": int(len(support_nodes)),
    }
    return result


def _run_ccx_chain(data, skfem_mesh, binding, workdir, executable, timeout):
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    metadata = write_ccx_input(data, workdir / "job.inp")
    metadata["input_validation"] = validate_ccx_input(
        workdir / "job.inp", metadata["applied_force_n"])
    dat_path, _ = run_ccx(workdir / "job.inp", workdir, executable, timeout)
    result = _extract_ccx_results(data, dat_path)
    return result, metadata


def _gmsh_chain(output_dir, signatures, executable, timeout, size_mm=MESH_SIZE_MM):
    analysis = analyze_step(STEP_PATH)
    tags = {}
    for name, signature in signatures.items():
        hits = [
            s for s in analysis["surfaces"]
            if abs(s["area_mm2"] - signature["cad_area_mm2"]) / signature["cad_area_mm2"] <= 1e-6
            and all(abs(a - b) <= 1e-6 for a, b in zip(s["center_mm"], signature["center_mm"]))
        ]
        require(len(hits) == 1, f"Gmsh signature match for {name}: {len(hits)}")
        tags[name] = hits[0]["tag"]
    output_dir.mkdir(parents=True, exist_ok=True)
    mesh_path = Path(output_dir) / "mesh.msh"
    started = time.perf_counter()
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("Mesh.RandomSeed", 1)
    try:
        solid, _surfaces = load_step(STEP_PATH)
        gmsh.model.addPhysicalGroup(3, [solid], name="solid")
        for name, tag in tags.items():
            gmsh.model.addPhysicalGroup(2, [tag], name=name)
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.option.setNumber("Mesh.Algorithm3D", 1)
        gmsh.option.setNumber("Mesh.ElementOrder", 1)
        gmsh.option.setNumber("Mesh.RecombineAll", 0)
        gmsh.option.setNumber("Mesh.MeshSizeMin", size_mm)
        gmsh.option.setNumber("Mesh.MeshSizeMax", size_mm)
        gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
        gmsh.option.setNumber("Mesh.Optimize", 1)
        gmsh.option.setNumber("Mesh.MshFileVersion", 4.1)
        gmsh.option.setNumber("Mesh.Binary", 1)
        gmsh.model.mesh.generate(3)
        gmsh.write(str(mesh_path))
    finally:
        gmsh.finalize()
    wall = time.perf_counter() - started
    data = meshio.gmsh.read(mesh_path)
    coordinates = np.asarray(data.points, dtype=float)
    tets = np.asarray(data.cells_dict["tetra"])
    tris = np.asarray(data.cells_dict["triangle"])
    tags_tri = np.asarray(data.cell_data_dict["gmsh:physical"]["triangle"])
    names_by_index = {}
    bc_indices = np.zeros(len(tris), dtype=int)
    for name in ("support", "load"):
        group_id = int(data.field_data[name][0])
        bc_indices[tags_tri == group_id] = 1
        names_by_index[1] = name if name == "support" else names_by_index.get(1, name)
    # Build arrays in _mesh_arrays shape: bc index 1=support, 2=load.
    bc_indices = np.where(bc_indices == 1, 1, 0)
    support_tag = int(data.field_data["support"][0])
    load_tag = int(data.field_data["load"][0])
    bc_indices = np.zeros(len(tris), dtype=int)
    bc_indices[tags_tri == support_tag] = 1
    bc_indices[tags_tri == load_tag] = 2
    names_by_index = {1: "support", 2: "load"}
    arrays = (coordinates, tets, tris, bc_indices, names_by_index)
    skfem_mesh, binding = _binding_from_groups(*arrays)
    scikit_result, _nodal = solve_scikit(skfem_mesh, binding)
    ccx_result, metadata = _run_ccx_chain(
        data, skfem_mesh, binding, Path(output_dir) / "calculix", executable, timeout
    )
    determinants = tet_determinants(coordinates, tets)
    return {
        "backend": "gmsh",
        "size_mm": float(size_mm),
        "tetrahedra": int(len(tets)),
        "points": int(len(coordinates)),
        "volume_mm3": float(np.abs(determinants).sum() / 6.0),
        "determinants_one_sign": bool(np.all(determinants > 0) or np.all(determinants < 0)),
        "generation_wall_time_s": wall,
        "mesh_sha256": hashlib.sha256(mesh_path.read_bytes()).hexdigest(),
        "scikit_targets": {t: float(scikit_result[t]) for t in TARGETS},
        "calculix_targets": {t: float(ccx_result[t]) for t in TARGETS},
        "signatures": signatures,
        "tags": tags,
        "ccx_metadata": metadata,
    }


def _netgen_chain(output_dir, signatures, executable, timeout, maxh_mm=MESH_SIZE_MM):
    from netgen.occ import OCCGeometry

    geo = OCCGeometry(str(STEP_PATH))
    records = _face_records(geo)
    for record, face in zip(records, geo.faces):
        record["bounding_box"] = _face_bbox(face)
    mapping = classify_support_load(records, signatures)
    region_by_index = {i: "other" for i in range(len(records))}
    for name, index in mapping.items():
        region_by_index[index] = name
    mesh, wall = _generate_netgen(STEP_PATH, region_by_index, maxh=maxh_mm)
    coordinates, tets, tris, bc_indices, names_by_index = _mesh_arrays(mesh)
    skfem_mesh, binding = _binding_from_groups(
        coordinates, tets, tris, bc_indices, names_by_index
    )
    scikit_result, _nodal = solve_scikit(skfem_mesh, binding)
    # meshio data for ccx: tags by region name.
    region_tags = {"support": 2, "load": 3, "other": 4}
    tags_tri = np.empty(len(tris), dtype=int)
    for index, name in names_by_index.items():
        tags_tri[bc_indices == index] = region_tags.get(name, 4)
    tets_arr = np.asarray(tets)
    flipped = bool(np.median(tet_determinants(coordinates, tets_arr)) < 0)
    if flipped:
        tets_arr = tets_arr[:, [0, 2, 1, 3]]
    data = meshio.Mesh(
        points=np.asarray(coordinates, dtype=float),
        cells=[("tetra", tets_arr), ("triangle", np.asarray(tris))],
        cell_data={"gmsh:physical": [np.ones(len(tets_arr), dtype=int), tags_tri]},
        field_data={
            "solid": np.array([1, 3]),
            "support": np.array([region_tags["support"], 2]),
            "load": np.array([region_tags["load"], 2]),
            "other": np.array([region_tags["other"], 2]),
        },
    )
    ccx_result, metadata = _run_ccx_chain(
        data, skfem_mesh, binding, Path(output_dir) / "calculix", executable, timeout
    )
    determinants = tet_determinants(coordinates, tets)
    return {
        "backend": "netgen",
        "maxh_mm": float(maxh_mm),
        "tetrahedra": int(len(tets)),
        "points": int(len(coordinates)),
        "volume_mm3": float(np.abs(determinants).sum() / 6.0),
        "determinants_one_sign": bool(np.all(determinants > 0) or np.all(determinants < 0)),
        "tetrahedra_orientation_flipped_for_ccx": flipped,
        "generation_wall_time_s": wall,
        "scikit_targets": {t: float(scikit_result[t]) for t in TARGETS},
        "calculix_targets": {t: float(ccx_result[t]) for t in TARGETS},
        "mapping": mapping,
        "ccx_metadata": metadata,
    }


def run(output_dir, ccx=None, timeout=600, gmsh_size=MESH_SIZE_MM,
        netgen_maxh=MESH_SIZE_MM, config_path=None):
    output_dir = Path(output_dir)
    require(not output_dir.exists(), "Output directory must not exist")
    output_dir.mkdir(parents=True)
    config = json.loads(Path(config_path or CONFIG_PATH).read_text(encoding="utf-8"))
    signatures = load_signatures(config)
    provenance = json.loads(PROVENANCE_PATH.read_text(encoding="utf-8"))
    require(provenance["file_sha256"] == hashlib.sha256(STEP_PATH.read_bytes()).hexdigest(),
            "FTC-06 STEP hash mismatch vs provenance")
    executable = find_ccx(ccx)
    report = {
        "status": "failed",
        "phase": 12,
        "work_package": "FTC-06 admission + dual-backend smoke",
        "protocol_sha256": hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest(),
        "provenance": provenance,
        "environment": {"platform": platform.platform(),
                        "python": platform.python_version(),
                        "gmsh": gmsh.__version__ if hasattr(gmsh, "__version__") else None,
                        "calculix": executable},
        "signatures": signatures,
    }
    try:
        gmsh_result = _gmsh_chain(
            output_dir / "gmsh", signatures, executable, timeout, size_mm=gmsh_size)
        netgen_result = _netgen_chain(
            output_dir / "netgen", signatures, executable, timeout, maxh_mm=netgen_maxh)
        analytic_volume = float(provenance["geometry_reference"]["volume_mm3"])
        analytic_area = float(provenance["geometry_reference"]["surface_area_mm2"])
        report["gmsh"] = gmsh_result
        report["netgen"] = netgen_result
        diffs = {}
        for chain in ("scikit_targets", "calculix_targets"):
            diffs[chain] = {
                t: abs(float(netgen_result[chain][t]) - float(gmsh_result[chain][t]))
                / abs(float(gmsh_result[chain][t]))
                for t in TARGETS
            }
        report["comparison"] = {
            "target_diffs_vs_gmsh": diffs,
            "volume_relative_errors": {
                "gmsh": abs(gmsh_result["volume_mm3"] - analytic_volume) / analytic_volume,
                "netgen": abs(netgen_result["volume_mm3"] - analytic_volume) / analytic_volume,
            },
        }
        report["gates"] = {
            "both_backends_valid_meshes": all([
                gmsh_result["determinants_one_sign"], netgen_result["determinants_one_sign"],
                report["comparison"]["volume_relative_errors"]["gmsh"] <= 0.01,
                report["comparison"]["volume_relative_errors"]["netgen"] <= 0.01,
            ]),
            "scikit_targets_within_5pct": all(v <= 0.05 for v in diffs["scikit_targets"].values()),
            "calculix_targets_within_5pct": all(v <= 0.05 for v in diffs["calculix_targets"].values()),
        }
        report["status"] = "passed" if all(report["gates"].values()) else "failed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        if output_dir.exists():
            write_json(output_dir / "report.json", report)
            write_sha256sums(output_dir)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--gmsh-size", type=float, default=MESH_SIZE_MM)
    parser.add_argument("--netgen-maxh", type=float, default=MESH_SIZE_MM)
    parser.add_argument("--ccx")
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()
    try:
        report = run(args.output, ccx=args.ccx, timeout=args.timeout,
                     gmsh_size=args.gmsh_size, netgen_maxh=args.netgen_maxh,
                     config_path=args.config)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({
        "status": report["status"],
        "gates": report.get("gates"),
        "comparison": report.get("comparison"),
        "gmsh_targets": report.get("gmsh", {}).get("scikit_targets"),
        "netgen_targets": report.get("netgen", {}).get("scikit_targets"),
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
