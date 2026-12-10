"""Graded size-field transition correspondence (Gmsh field vs Netgen face maxh).

Bins tetrahedra by centroid radial distance from the hole axis and compares
median element edge length profiles between the Gmsh graded mesh (bore
Threshold field) and the Netgen face-maxh mesh at the same nominal sizes.
Runs in the isolated NGSolve venv (gmsh + netgen both present).
"""

import argparse
import json
from pathlib import Path
import time

import meshio
import numpy as np

from .phase11_reference import require, write_json, write_sha256sums
from .phase12_backend_probe import _mesh_arrays
from .phase12_migration import _face_records, classify_faces
from .phase12_remaining import _generate_netgen
from .phase13_design import Design, bind_design, generate_mesh
from ..geometry3d import analyze_step
from .static_milestone import CENTER, expected_areas

ROOT = Path(__file__).resolve().parents[2]
STEP_PATH = ROOT / "artifacts" / "phase11" / "v1" / "plate-r4" / "geometry.step"
SIZE_MM = 1.8
LOCAL_MM = 0.936
BINS = ((4.0, 5.0), (5.0, 6.0), (6.0, 7.0), (7.0, 8.0), (8.0, 10.0),
        (10.0, 13.0), (13.0, 17.0), (17.0, 24.0), (24.0, float("inf")))


def radial_profile(coordinates, tetrahedra, bins=BINS):
    """Median mean-edge-length per radial bin from the hole axis (pure)."""
    coordinates = np.asarray(coordinates, dtype=float)
    tetrahedra = np.asarray(tetrahedra)
    vertices = coordinates[tetrahedra]
    edges = [
        np.linalg.norm(vertices[:, a] - vertices[:, b], axis=1)
        for a, b in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
    ]
    mean_edge = np.mean(edges, axis=0)
    centroids = vertices.mean(axis=1)
    radial = np.hypot(centroids[:, 0] - CENTER[0], centroids[:, 1] - CENTER[1])
    profile = []
    for low, high in bins:
        mask = (radial >= low) & (radial < high)
        profile.append({
            "radial_range_mm": [low, None if high == float("inf") else high],
            "count": int(mask.sum()),
            "median_edge_mm": float(np.median(mean_edge[mask])) if mask.any() else None,
        })
    return profile


def _gmsh_graded(output_dir):
    design = Design(4.0, 6.0)
    analysis = analyze_step(STEP_PATH)
    cad_binding = bind_design(analysis, design)
    mesh_path = Path(output_dir) / "gmsh-graded.msh"
    started = time.perf_counter()
    generate_mesh(STEP_PATH, mesh_path, design, cad_binding, SIZE_MM)
    wall = time.perf_counter() - started
    data = meshio.gmsh.read(mesh_path)
    return data.points, data.cells_dict["tetra"], wall


def _netgen_graded():
    from netgen.occ import OCCGeometry

    geo = OCCGeometry(str(STEP_PATH))
    records = _face_records(geo)
    mapping, errors = classify_faces(records, expected_areas(4.0))
    require(not errors, f"plate binding failed: {errors}")
    region_by_index = {idx: name for name, idx in mapping.items()}
    mesh, wall = _generate_netgen(
        STEP_PATH, region_by_index, maxh=SIZE_MM,
        face_maxh_byRegion={"bore": LOCAL_MM},
    )
    coordinates, tets, _tris, _bc, _names = _mesh_arrays(mesh)
    return coordinates, tets, wall


def run(output_dir):
    output_dir = Path(output_dir)
    require(not output_dir.exists(), "Output directory must not exist")
    output_dir.mkdir(parents=True)
    report = {"status": "failed", "size_mm": SIZE_MM, "local_mm": LOCAL_MM}
    try:
        g_coords, g_tets, g_wall = _gmsh_graded(output_dir)
        n_coords, n_tets, n_wall = _netgen_graded()
        gmsh_profile = radial_profile(g_coords, g_tets)
        netgen_profile = radial_profile(n_coords, n_tets)
        deviations = []
        for g_bin, n_bin in zip(gmsh_profile, netgen_profile):
            if g_bin["median_edge_mm"] and n_bin["median_edge_mm"]:
                deviations.append({
                    "radial_range_mm": g_bin["radial_range_mm"],
                    "gmsh_median_edge_mm": g_bin["median_edge_mm"],
                    "netgen_median_edge_mm": n_bin["median_edge_mm"],
                    "relative_diff": abs(
                        n_bin["median_edge_mm"] - g_bin["median_edge_mm"]
                    ) / g_bin["median_edge_mm"],
                })
        report.update({
            "gmsh": {"tetrahedra": int(len(g_tets)), "generation_wall_time_s": g_wall,
                     "profile": gmsh_profile},
            "netgen": {"tetrahedra": int(len(n_tets)), "generation_wall_time_s": n_wall,
                       "profile": netgen_profile},
            "bin_deviations": deviations,
            "max_bin_relative_deviation": max(
                (d["relative_diff"] for d in deviations), default=None),
            "status": "passed",
        })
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
    args = parser.parse_args()
    try:
        report = run(args.output)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({
        "status": report["status"],
        "max_bin_relative_deviation": report.get("max_bin_relative_deviation"),
        "gmsh_profile": [(b["radial_range_mm"], round(b["median_edge_mm"], 3) if b["median_edge_mm"] else None) for b in report.get("gmsh", {}).get("profile", [])],
        "netgen_profile": [(b["radial_range_mm"], round(b["median_edge_mm"], 3) if b["median_edge_mm"] else None) for b in report.get("netgen", {}).get("profile", [])],
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
