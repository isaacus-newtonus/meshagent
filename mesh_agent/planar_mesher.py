"""Generate, export and independently audit a planar reference mesh."""

import argparse
import json
import math
from pathlib import Path
import platform
import subprocess
import sys

import gmsh

from .planar_evaluator import CASES, COORDINATE_TOLERANCE_MM, evaluate, refinement_boundary


GLOBAL_SIZE_MM = 3.5
HOLE_SIZE_MM = 0.75
TRANSITION_MM = 5.0
RANDOM_SEED = 1
DEFAULT_GENERATION_TIMEOUT_S = 30.0
LOCAL_SIZING = {
    "l-shape": (0.55, 5.0),
    "narrow-gap": (0.20, 2.5),
    "narrow-gap-training": (0.24, 3.0),
    "narrow-gap-validation": (0.20, 2.5),
    "narrow-gap-unseen": (0.20, 2.5),
    "narrow-gap-unseen-v2": (0.20, 2.5),
    "narrow-gap-unseen-v3": (0.20, 2.5),
    "triple-hole-aligned": (0.75, 5.0),
    "triple-hole-staggered": (0.75, 5.0),
    "triple-hole-mixed": (0.75, 5.0),
}


def make_geometry(plate):
    occ = gmsh.model.occ
    domain = occ.addRectangle(0, 0, 0, plate.width_mm, plate.height_mm)
    tools = [(2, occ.addDisk(*hole.center, 0, hole.radius_mm, hole.radius_mm)) for hole in plate.holes]
    tools.extend((2, occ.addRectangle(box.x_min, box.y_min, 0, box.x_max - box.x_min, box.y_max - box.y_min))
                 for box in plate.cutouts)
    if tools:
        surface, _ = occ.cut([(2, domain)], tools)
        [(dimension, domain)] = surface
        if dimension != 2:
            raise ValueError("The plate cut did not produce a planar surface")
    occ.synchronize()

    by_name = {}
    straight = plate.straight_boundaries
    for _, tag in gmsh.model.getBoundary([(2, domain)], oriented=False):
        x, y, _ = occ.getCenterOfMass(1, tag)
        if gmsh.model.getType(1, tag) in {"Circle", "Ellipse"}:
            name, = (hole.name for hole in plate.holes
                     if math.dist((x, y), hole.center) <= COORDINATE_TOLERANCE_MM)
        else:
            center = (x, y)
            name, = (name for name, (axis, coordinate, start, end) in straight.items()
                     if abs(center[axis] - coordinate) <= COORDINATE_TOLERANCE_MM
                     and abs(center[1 - axis] - (start + end) / 2) <= COORDINATE_TOLERANCE_MM)
        if name in by_name:
            raise ValueError(f"Duplicate geometric boundary {name!r}")
        by_name[name] = tag
    if by_name.keys() != set(plate.boundaries):
        raise ValueError(f"Unexpected geometric boundaries {sorted(by_name)}")

    gmsh.model.addPhysicalGroup(2, [domain], tag=1, name="domain")
    for physical_tag, name in enumerate(plate.boundaries, start=1):
        gmsh.model.addPhysicalGroup(1, [by_name[name]], tag=physical_tag, name=name)
    return by_name


def configure_size_field(case, boundaries, refined, local_size, transition, global_size_mm=GLOBAL_SIZE_MM):
    target_type = "CurvesList"
    if refined:
        targets = [boundaries[refined]]
    elif case == "l-shape":
        vertical = gmsh.model.getBoundary([(1, boundaries["notch_vertical"])], oriented=False)
        horizontal = gmsh.model.getBoundary([(1, boundaries["notch_horizontal"])], oriented=False)
        [(dimension, corner)] = set(vertical) & set(horizontal)
        if dimension != 0:
            raise ValueError("The notch edges must meet at a point")
        targets, target_type = [corner], "PointsList"
    elif case.startswith("triple-hole"):
        targets = [tag for name, tag in boundaries.items() if name.startswith("hole")]
    else:
        targets = [boundaries["left_obstacle_east"], boundaries["right_obstacle_west"]]

    field = gmsh.model.mesh.field
    distance = field.add("Distance")
    field.setNumbers(distance, target_type, targets)
    field.setNumber(distance, "Sampling", 100)
    threshold = field.add("Threshold")
    for name, value in {"InField": distance, "SizeMin": local_size, "SizeMax": global_size_mm,
                        "DistMin": 0, "DistMax": transition}.items():
        field.setNumber(threshold, name, value)
    field.setAsBackgroundMesh(threshold)


def export_candidate(case, path, *, refine=None, sizing=None, global_size_mm=GLOBAL_SIZE_MM,
                     algorithm=6, random_seed=RANDOM_SEED):
    plate = CASES[case]
    refined = refinement_boundary(case, refine)
    if sizing is None:
        sizing = (HOLE_SIZE_MM, TRANSITION_MM) if refined else LOCAL_SIZING.get(case, (None, None))
    local_size, transition = sizing
    gmsh.initialize([], readConfigFiles=False)
    try:
        settings = {
            "General.Terminal": 0,
            "General.NumThreads": 1,
            "Mesh.RandomSeed": random_seed,
            "Mesh.Algorithm": algorithm,  # 6: Frontal-Delaunay, 5: Delaunay
            "Mesh.ElementOrder": 1,
            "Mesh.RecombineAll": 0,
            "Mesh.MeshSizeMax": global_size_mm,
            "Mesh.MeshSizeMin": local_size if local_size is not None else GLOBAL_SIZE_MM,
            "Mesh.MeshSizeFromPoints": 0,
            "Mesh.MeshSizeFromCurvature": 0,
            "Mesh.MeshSizeExtendFromBoundary": 0,
            "Mesh.MshFileVersion": 4.1,
        }
        for name, value in settings.items():
            gmsh.option.setNumber(name, value)
        gmsh.model.add(case)
        boundaries = make_geometry(plate)
        if local_size is not None:
            configure_size_field(case, boundaries, refined, local_size, transition, global_size_mm)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def run(case, output, *, refine=None, timeout_s=DEFAULT_GENERATION_TIMEOUT_S):
    refined = refinement_boundary(case, refine)
    if not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("--timeout must be a finite positive number of seconds")
    sizing = (HOLE_SIZE_MM, TRANSITION_MM) if refined else LOCAL_SIZING.get(case, (None, None))
    output.mkdir(parents=True)
    candidate = output / "candidate.msh"
    staged = output / ".generating.msh"
    job = json.dumps({"case": case, "refine": refine, "sizing": sizing})
    try:
        subprocess.run(
            [sys.executable, "-m", "mesh_agent.planar_worker", str(staged.resolve()), job],
            cwd=Path(__file__).resolve().parent.parent,
            check=True, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout_s,
        )
        staged.replace(candidate)
    except subprocess.TimeoutExpired:
        report = {"status": "failed", "case": case, "failure_code": "generation_timeout",
                  "failures": [f"Generation exceeded the {timeout_s:g} s timeout"]}
    except subprocess.CalledProcessError as error:
        detail = error.stderr.strip() or f"Worker exited with status {error.returncode}"
        report = {"status": "failed", "case": case, "failure_code": "generation_failed",
                  "failures": [detail]}
    except OSError as error:
        report = {"status": "failed", "case": case, "failure_code": "generation_failed",
                  "failures": [f"Could not produce the candidate mesh: {error}"]}
    else:
        report = evaluate(candidate, case, refine=refine)
        if report["status"] == "passed":
            mesh = output / "mesh.msh"
            candidate.replace(mesh)
            report["mesh_file"] = mesh.name
        else:
            report["failure_code"] = "mesh_evaluation_failed"
    finally:
        staged.unlink(missing_ok=True)

    report["generator"] = {
        "gmsh": gmsh.__version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "algorithm": "Frontal-Delaunay",
        "threads": 1,
        "seed": RANDOM_SEED,
        "timeout_s": timeout_s,
        "global_size_mm": GLOBAL_SIZE_MM,
        "hole_size_mm": HOLE_SIZE_MM if refined else None,
        "transition_mm": TRANSITION_MM if refined else None,
    }
    if refine is not None:
        report["generator"]["refined_boundary"] = refined
    if case in LOCAL_SIZING:
        local_size, transition = sizing
        report["generator"].update(local_size_mm=local_size, transition_mm=transition)
    report_path = output / "report.json"
    report_path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("--refine", choices=("left", "right"), help="hole to refine for double-hole")
    parser.add_argument("--output", type=Path, required=True, help="new output directory")
    parser.add_argument("--timeout", type=float, default=DEFAULT_GENERATION_TIMEOUT_S, metavar="SECONDS",
                        help="generation and export time limit (default: %(default)s seconds)")
    args = parser.parse_args()
    try:
        report = run(args.case, args.output, refine=args.refine, timeout_s=args.timeout)
    except ValueError as error:
        parser.error(str(error))
    except OSError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Report: {args.output / 'report.json'}")
    for failure in report["failures"]:
        print(failure, file=sys.stderr)
    if report["status"] == "passed":
        print(f"Mesh: {args.output / report['mesh_file']}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
