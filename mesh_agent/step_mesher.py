"""Generate and validate a locally refined tetrahedral mesh from one STEP solid."""

import argparse
from dataclasses import asdict
from hashlib import file_digest
import json
import math
from pathlib import Path
import statistics
import sys

import gmsh

from .config import MeshSettings, MeshTask, load_task
from .step_evaluator import evaluate_step_mesh


def create_demo_step(path):
    gmsh.model.add("plate")
    occ = gmsh.model.occ
    plate = occ.addBox(0, 0, 0, 40, 24, 6)
    bore = occ.addCylinder(20, 12, -1, 0, 0, 8, 4)
    occ.cut([(3, plate)], [(3, bore)])
    occ.synchronize()
    gmsh.write(str(path))
    gmsh.model.remove()


def load_step(path):
    if path.suffix.lower() not in {".step", ".stp"} or not path.is_file():
        raise ValueError(f"Expected an existing .step or .stp file: {path}")

    gmsh.model.add("solid")
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    try:
        gmsh.model.occ.importShapes(str(path))
        gmsh.model.occ.synchronize()
    except Exception as error:  # Gmsh reports native errors as plain Exception.
        raise ValueError(f"Could not import STEP file: {error}") from error

    solids = gmsh.model.getEntities(3)
    if len(solids) != 1:
        raise ValueError(f"Expected one STEP solid, found {len(solids)}")

    boundary = sorted(set(gmsh.model.getBoundary(solids, oriented=False)))
    if not boundary or set(boundary) != set(gmsh.model.getEntities(2)):
        raise ValueError("The STEP solid must have a boundary and no detached surfaces")

    surfaces = [
        {
            "tag": tag,
            "type": gmsh.model.getType(dim, tag),
            "bounding_box_mm": list(gmsh.model.getBoundingBox(dim, tag)),
        }
        for dim, tag in boundary
    ]
    return solids[0][1], surfaces


def configure_mesh(settings, solid, selected, other_surfaces, *, boundary_groups=None):
    gmsh.model.addPhysicalGroup(3, [solid], name="solid")
    if boundary_groups is None:
        boundary_groups = {"refined_boundary": selected}
        if other_surfaces:
            boundary_groups["other_boundary"] = other_surfaces
    for name, tags in boundary_groups.items():
        gmsh.model.addPhysicalGroup(2, tags, name=name)

    options = {
        "General.NumThreads": 1,
        "Mesh.Algorithm3D": 1,  # Delaunay
        "Mesh.ElementOrder": 1,
        "Mesh.RecombineAll": 0,
        "Mesh.MeshSizeMin": settings.local_size_mm,
        "Mesh.MeshSizeMax": settings.global_size_mm,
        "Mesh.MeshSizeFromPoints": 0,
        "Mesh.MeshSizeFromCurvature": 0,
        "Mesh.MeshSizeExtendFromBoundary": 0,
        "Mesh.Optimize": 1,
        "Mesh.MshFileVersion": 4.1,
    }
    for option, value in options.items():
        gmsh.option.setNumber(option, value)

    field = gmsh.model.mesh.field
    distance = field.add("Distance")
    field.setNumbers(distance, "SurfacesList", selected)
    field.setNumber(distance, "Sampling", 100)
    threshold = field.add("Threshold")
    field.setNumber(threshold, "InField", distance)
    field.setNumber(threshold, "SizeMin", settings.local_size_mm)
    field.setNumber(threshold, "SizeMax", settings.global_size_mm)
    field.setNumber(threshold, "DistMin", 0)
    field.setNumber(threshold, "DistMax", settings.transition_distance_mm)
    field.setAsBackgroundMesh(threshold)


def boundary_statistics(edge_lengths):
    return {
        "triangles": len(edge_lengths),
        "median_triangle_longest_edge_mm": (
            float(statistics.median(edge_lengths)) if len(edge_lengths) else None
        ),
    }


def inspect_mesh(solid, selected, other_surfaces, settings):
    mesh = gmsh.model.mesh
    types, element_groups, _ = mesh.getElements(3, solid)
    tetrahedron = mesh.getElementType("Tetrahedron", 1)
    if list(types) != [tetrahedron] or len(element_groups[0]) == 0:
        return {}, ["Expected a nonempty mesh of first-order tetrahedra"]

    elements = element_groups[0]
    count = len(elements)
    determinants = list(map(float, mesh.getElementQualities(elements, "minDetJac")))
    qualities = list(map(float, mesh.getElementQualities(elements, "minSICN")))
    invalid = sum(not math.isfinite(value) or value <= 0 for value in determinants)
    finite_qualities = [value for value in qualities if math.isfinite(value)]
    low_quality = sum(value < settings.low_quality_sicn_threshold for value in finite_qualities)
    low_quality_fraction = low_quality / count

    triangle = mesh.getElementType("Triangle", 1)
    surface_edges = {}
    for surface in selected + other_surfaces:
        surface_types, groups, _ = mesh.getElements(2, surface)
        if list(surface_types) == [triangle] and len(groups[0]):
            surface_edges[surface] = mesh.getElementQualities(groups[0], "maxEdge")

    boundary_metrics = {}
    for name, surfaces in (("refined_boundary", selected), ("other_boundary", other_surfaces)):
        edges = [edge for surface in surfaces for edge in surface_edges.get(surface, ())]
        boundary_metrics[name] = boundary_statistics(edges)

    metrics = {
        "nodes": len(mesh.getNodes()[0]),
        "tetrahedra": count,
        "nonpositive_or_nonfinite_jacobians": invalid,
        "min_sicn": min(finite_qualities, default=None),
        "low_quality_tetrahedra": low_quality,
        "low_quality_fraction": low_quality_fraction,
        "boundary": boundary_metrics,
        "boundary_surfaces": [
            {"tag": tag, **boundary_statistics(edges)} for tag, edges in sorted(surface_edges.items())
        ],
    }
    failures = []
    if count > settings.max_tetrahedra:
        failures.append(f"Tetrahedron count {count} exceeds {settings.max_tetrahedra}")
    if invalid:
        failures.append(f"{invalid} tetrahedra have nonpositive or nonfinite Jacobians")
    if len(finite_qualities) != count:
        failures.append(f"{count - len(finite_qualities)} tetrahedra have nonfinite SICN")
    if low_quality_fraction > settings.max_low_quality_fraction:
        failures.append(
            f"{low_quality_fraction:.2%} of tetrahedra have SICN below {settings.low_quality_sicn_threshold:g}. "
            f"The limit is {settings.max_low_quality_fraction:.2%}"
        )
    missing = sorted(set(selected + other_surfaces) - surface_edges.keys())
    if missing:
        failures.append(f"Boundary surfaces without first-order triangles: {missing}")
    return metrics, failures


def generate(task, output, solid, surfaces, *, output_created=False):
    available = {surface["tag"] for surface in surfaces}
    selected = task.refined_surface_tags
    unknown = sorted(set(selected) - available)
    if unknown:
        raise ValueError(f"Unknown boundary surface tags {unknown}. Use inspect to list tags.")
    other_surfaces = tuple(sorted(available - set(selected)))

    path = task.input_step
    with path.open("rb") as source:
        source_hash = file_digest(source, "sha256").hexdigest()
    if not output_created:
        output.mkdir(parents=True)
    settings = task.settings
    configure_mesh(settings, solid, selected, other_surfaces)
    report = {
        "status": "failed",
        "input_step": str(path.resolve()),
        "input_step_sha256": source_hash,
        "gmsh_version": gmsh.__version__,
        "settings": {**asdict(settings), "refined_surface_tags": selected},
        "attempts": [],
    }
    mesh_path = output / "mesh.msh"
    for algorithm, name in ((6, "Frontal-Delaunay"), (5, "Delaunay")):
        gmsh.model.mesh.clear()
        gmsh.option.setNumber("Mesh.Algorithm", algorithm)
        attempt = {"surface_algorithm": name, "volume_algorithm": "Delaunay"}
        report["attempts"].append(attempt)
        try:
            gmsh.model.mesh.generate(3)
        except Exception as error:  # Gmsh reports native errors as plain Exception.
            attempt["failures"] = [str(error)]
            continue

        metrics, failures = inspect_mesh(solid, selected, other_surfaces, settings)
        attempt.update(metrics=metrics, failures=failures)
        if not failures:
            pending_mesh = output / ".mesh-pending.msh"
            try:
                gmsh.write(str(pending_mesh))
                independent = evaluate_step_mesh(pending_mesh)
                attempt["independent_evaluation"] = independent
                if independent["status"] != "passed":
                    attempt["failures"].extend(independent["failures"])
                else:
                    pending_mesh.replace(mesh_path)
                    report.update(status="passed", mesh=mesh_path.name)
            except Exception as error:
                attempt["failures"].append(f"Could not export or independently validate mesh: {error}")
            finally:
                pending_mesh.unlink(missing_ok=True)
            break

    report_path = output / "report.json"
    report_path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(f"Report: {report_path}")
    if report["status"] == "passed":
        print(f"Mesh: {mesh_path}")
        return 0
    for failure in report["attempts"][-1]["failures"]:
        print(failure, file=sys.stderr)
    return 1


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="create and mesh a sample plate with a through-hole")
    inspect = commands.add_parser("inspect", help="list STEP boundary surface tags")
    generate = commands.add_parser("generate", help="mesh a STEP solid with selected refined surfaces")
    run = commands.add_parser("run", help="execute a JSON mesh task")
    inspect.add_argument("step", type=Path)
    generate.add_argument("step", type=Path)
    generate.add_argument("--surface", type=int, nargs="+", required=True, metavar="TAG")
    run.add_argument("task", type=Path)
    for command in (demo, generate, run):
        command.add_argument("--output", type=Path, required=True, help="new output directory")
    for command in (demo, generate):
        command.add_argument("--global-size", type=float, default=MeshSettings.global_size_mm, metavar="MM")
        command.add_argument("--local-size", type=float, default=MeshSettings.local_size_mm, metavar="MM")
        command.add_argument("--transition", type=float, default=MeshSettings.transition_distance_mm, metavar="MM")
        command.add_argument("--max-elements", type=int, default=MeshSettings.max_tetrahedra)
        command.add_argument("--quality-threshold", type=float, default=MeshSettings.low_quality_sicn_threshold)
        command.add_argument("--max-low-quality-fraction", type=float, default=MeshSettings.max_low_quality_fraction)

    args = parser.parse_args()
    if args.command in {"demo", "generate"}:
        try:
            args.settings = MeshSettings(
                global_size_mm=args.global_size,
                local_size_mm=args.local_size,
                transition_distance_mm=args.transition,
                max_tetrahedra=args.max_elements,
                low_quality_sicn_threshold=args.quality_threshold,
                max_low_quality_fraction=args.max_low_quality_fraction,
            )
        except ValueError as error:
            parser.error(str(error))
    return args


def main():
    args = parse_args()
    gmsh.initialize([], readConfigFiles=False)
    gmsh.option.setNumber("General.Terminal", 0)
    try:
        if args.command == "inspect":
            solid, surfaces = load_step(args.step)
            print(json.dumps({"unit": "mm", "solid": solid, "surfaces": surfaces}, indent=2))
            return 0
        if args.command == "demo":
            args.output.mkdir(parents=True)
            path = args.output / "plate.step"
            create_demo_step(path)
            solid, surfaces = load_step(path)
            selected = tuple(surface["tag"] for surface in surfaces if surface["type"] == "Cylinder")
            if len(selected) != 1:
                raise ValueError(f"Expected one cylindrical hole wall, found {len(selected)}")
            task = MeshTask(path, selected, args.settings)
            return generate(task, args.output, solid, surfaces, output_created=True)
        task = load_task(args.task) if args.command == "run" else MeshTask(args.step, tuple(args.surface), args.settings)
        solid, surfaces = load_step(task.input_step)
        return generate(task, args.output, solid, surfaces)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    sys.exit(main())
