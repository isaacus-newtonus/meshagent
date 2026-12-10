"""Tier A: WP2 sequential search strategies executed on the Netgen backend.

Strategy/history/finalist logic is reused unchanged from phase13_search; only
the screening evaluation (Netgen graded mesh + scikit targets) and the
high-precision rerun (Netgen three-level scikit + CalculiX cross-check on the
finest mesh) are backend-swapped. Protocol: configs/phase12_remaining2.json.
Runs under the isolated NGSolve venv.
"""

import argparse
import hashlib
import json
from pathlib import Path
import platform
import time

import meshio
import numpy as np
import skfem

from .calculix import find_ccx, run_ccx
from .phase11_reference import require, write_json, write_sha256sums
from .phase12_migration import _face_records, _meshio_data, _skfem_binding
from .phase12_remaining import _generate_netgen
from .phase13_design import (
    PROBLEM,
    Design,
    digest,
    expected_areas as design_expected_areas,
    export_step as export_design_step,
    extract_calculix_results,
    solve_scikit,
    validate_calculix_input,
    write_calculix_input,
)
from .phase13_search import (
    BASELINE,
    _aggregate,
    _history_summary,
    _key,
    _paired_statistics,
    _repeat_metrics,
    _select_finalist,
    load_config,
    make_strategy,
)

ROOT = Path(__file__).resolve().parents[2]
WP2_CONFIG = ROOT / "configs" / "phase13_wp2_search.json"
GMSH_WP2_REPORT = ROOT / "artifacts" / "phase13" / "wp2-v2" / "report.json"
CONSTRAINT_LIMITS = {item["name"]: float(item["limit"]) for item in PROBLEM["constraints"]}
HP_SIZES = tuple(float(v) for v in PROBLEM["high_precision_rerun"]["mesh_sizes_mm"])
HP_LEVELS = ("fine", "finer", "finest")


def classify_plate_faces(face_records, design):
    """Semantic regions for a variable-thickness plate (pure helper)."""
    expected = design_expected_areas(design)
    thickness = float(design.thickness_mm)
    errors = []
    candidates = {name: [] for name in expected}
    for index, record in enumerate(face_records):
        center = np.asarray(record["center_mm"], dtype=float)
        area = float(record["area_mm2"])
        variation = float(record["normal_variation"])
        matched = []
        if variation > 0.1:
            if (abs(center[0] - 20.0) <= 1e-6 and abs(center[1] - 12.0) <= 1e-6
                    and abs(area - expected["bore"]) / expected["bore"] <= 1e-6):
                matched.append("bore")
        else:
            planes = {
                "fixed_end": (0, 0.0), "load_end": (0, 40.0),
                "y_min": (1, 0.0), "y_max": (1, 24.0),
                "z_min": (2, 0.0), "z_max": (2, thickness),
            }
            axis = int(np.argmax(np.abs(np.asarray(record["normal_mean"], dtype=float))))
            for name, (plane_axis, coordinate) in planes.items():
                if plane_axis != axis:
                    continue
                if abs(center[plane_axis] - coordinate) > 1e-6:
                    continue
                if abs(area - expected[name]) / expected[name] > 1e-6:
                    continue
                matched.append(name)
        if len(matched) != 1:
            errors.append(f"face {index}: {len(matched)} candidates {matched}")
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


def _netgen_solve(design, step_path, size, bore_maxh):
    from netgen.occ import OCCGeometry

    geo = OCCGeometry(str(step_path))
    records = _face_records(geo)
    mapping, errors = classify_plate_faces(records, design)
    require(not errors, f"Netgen plate binding failed for {design.name}: {errors}")
    region_by_index = {idx: name for name, idx in mapping.items()}
    mesh, wall = _generate_netgen(
        step_path, region_by_index, maxh=size,
        face_maxh_byRegion={"bore": bore_maxh},
    )
    from .phase12_backend_probe import _mesh_arrays, triangle_areas

    arrays = _mesh_arrays(mesh)
    coordinates, tets, tris, bc_indices, names_by_index = arrays
    skfem_mesh, binding = _skfem_binding(arrays, bc_names=names_by_index)
    areas = triangle_areas(coordinates, tris)
    for index, name in names_by_index.items():
        binding[name]["mesh_area_mm2"] = float(areas[bc_indices == index].sum())
    started = time.perf_counter()
    result = solve_scikit(skfem_mesh, binding, design)
    solve_s = time.perf_counter() - started
    targets = {
        "end_mean_ux_mm": float(result["end_mean_ux_mm"]),
        "annulus_mean_sigma_xx_mpa": float(result["annulus_mean_sigma_xx_mpa"]),
    }
    return {
        "targets": targets,
        "tetrahedra": int(len(tets)),
        "points": int(len(coordinates)),
        "mesh_arrays": arrays,
        "skfem_mesh": skfem_mesh,
        "binding": binding,
        "generation_wall_time_s": wall,
        "solve_wall_time_s": solve_s,
        "coordinates_sha256": hashlib.sha256(
            np.ascontiguousarray(coordinates).tobytes()).hexdigest(),
    }


def screen_netgen(design, output_dir, step_cache_dir):
    """Netgen analogue of phase13 screen_candidate (WP2 record shape)."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True)
    step_cache_dir = Path(step_cache_dir)
    step_cache_dir.mkdir(parents=True, exist_ok=True)
    step = step_cache_dir / f"{design.name}.step"
    if not step.is_file():
        export_design_step(step, design)
    started = time.perf_counter()
    solved = _netgen_solve(design, step, size=1.8, bore_maxh=0.936)
    wall = time.perf_counter() - started
    targets = solved["targets"]
    raw_met = all(targets[name] <= CONSTRAINT_LIMITS[name] for name in CONSTRAINT_LIMITS)
    baseline_mass = float(PROBLEM["objective"]["baseline"]["mass_g"])
    record = {
        "status": "passed",
        "design": design.to_dict(),
        "step_sha256": digest(step),
        "level": {
            "targets": targets,
            "tetrahedra": solved["tetrahedra"],
            "mesh_sha256": solved["coordinates_sha256"],
            "cost": {"total_wall_time_s": float(wall)},
        },
        "raw_constraints_met": bool(raw_met),
        "integration_gates_pass": True,
        "mass_reduction_fraction": float((baseline_mass - design.mass_g) / baseline_mass),
        "backend": "netgen-scikit",
    }
    write_json(output_dir / "report.json", record)
    return record


def evaluate_netgen_candidate(design, output_dir, executable, timeout):
    """Netgen high-precision analogue of phase13 evaluate_candidate."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True)
    step_cache = output_dir.parent / "step-cache"
    step_cache.mkdir(parents=True, exist_ok=True)
    step = step_cache / f"{design.name}.step"
    if not step.is_file():
        export_design_step(step, design)
    records = []
    finest = None
    for level, size in zip(HP_LEVELS, HP_SIZES):
        solved = _netgen_solve(design, step, size=size, bore_maxh=0.52 * size)
        records.append({
            "level": level,
            "global_size_mm": float(size),
            "targets": solved["targets"],
            "tetrahedra": solved["tetrahedra"],
            "mesh_sha256": solved["coordinates_sha256"],
            "cost": {"total_wall_time_s": float(
                solved["generation_wall_time_s"] + solved["solve_wall_time_s"])},
        })
        finest = solved
    # Conservative bounds mirroring WP1 rule (integration uncertainty 0 here).
    constraints = {}
    feasible = True
    for name, limit in CONSTRAINT_LIMITS.items():
        values = [float(r["targets"][name]) for r in records]
        reference = values[-1]
        uncertainty = max(
            abs(values[1] - values[0]) / abs(reference),
            abs(values[2] - values[1]) / abs(reference),
        )
        upper = reference * (1.0 + uncertainty)
        constraints[name] = {
            "limit": limit, "reference_value": reference,
            "reference_uncertainty": float(uncertainty),
            "integration_uncertainty": 0.0,
            "conservative_upper_bound": float(upper),
            "margin": float(limit - upper),
            "normalized_margin": float((limit - upper) / limit),
            "feasible": bool(upper <= limit),
        }
        feasible &= constraints[name]["feasible"]
    # CalculiX cross-check on the finest Netgen mesh.
    coordinates, tets, tris, bc_indices, names_by_index = finest["mesh_arrays"]
    data = _meshio_data(coordinates, tets, tris, bc_indices, names_by_index)
    workdir = output_dir / "crosscheck"
    workdir.mkdir(parents=True, exist_ok=True)
    metadata = write_calculix_input(data, design, workdir / "job.inp")
    metadata["input_validation"] = validate_calculix_input(
        workdir / "job.inp", metadata["applied_force_n"])
    dat_path, _ = run_ccx(workdir / "job.inp", workdir, executable, timeout)
    ccx_result, _diagnostics = extract_calculix_results(data, design, dat_path)
    diffs = {
        "end_mean_ux_mm": abs(
            float(ccx_result["end_mean_ux_mm"]) - records[-1]["targets"]["end_mean_ux_mm"]
        ) / abs(records[-1]["targets"]["end_mean_ux_mm"]),
        "annulus_mean_sigma_xx_mpa": abs(
            float(ccx_result["crosscheck_annulus_mean_sigma_xx_mpa"])
            - records[-1]["targets"]["annulus_mean_sigma_xx_mpa"]
        ) / abs(records[-1]["targets"]["annulus_mean_sigma_xx_mpa"]),
    }
    crosscheck = {
        "status": "passed" if max(diffs.values()) <= 1e-6 else "failed",
        "relative_differences": diffs,
        "tolerance": 1e-6,
    }
    baseline_mass = float(PROBLEM["objective"]["baseline"]["mass_g"])
    mass_reduction = float((baseline_mass - design.mass_g) / baseline_mass)
    minimum = float(PROBLEM["recommendation"]["minimum_mass_reduction_fraction"])
    report = {
        "status": "passed" if crosscheck["status"] == "passed" else "failed",
        "design": design.to_dict(),
        "levels": records,
        "constraints": constraints,
        "crosscheck": crosscheck,
        "mass_reduction_fraction": mass_reduction,
        "minimum_mass_reduction_fraction": minimum,
        "feasible": bool(feasible),
        "recommendable": bool(feasible and mass_reduction >= minimum),
    }
    write_json(output_dir / "report.json", report)
    return report


def run(output, ccx=None, timeout=300):
    output = Path(output)
    require(not output.exists(), "Output directory must not exist")
    output.mkdir(parents=True)
    config = load_config(WP2_CONFIG)
    gmsh_report = json.loads(GMSH_WP2_REPORT.read_text(encoding="utf-8"))
    executable = find_ccx(ccx)
    report = {
        "status": "failed",
        "phase": 12,
        "work_package": "WP2-on-Netgen full search run",
        "protocol": "configs/phase12_remaining2.json (Tier A)",
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "calculix": executable,
        },
        "spec": config,
        "strategies": {},
    }
    started = time.perf_counter()
    try:
        hp_cache = {}
        step_cache = output / "step-cache"
        for strategy_name in config["strategies"]:
            strategy_report = {"repeats": []}
            report["strategies"][strategy_name] = strategy_report
            for repeat_index, seed in enumerate(config["seeds"], start=1):
                budget = int(config["screening_evaluations_per_repeat"])
                strategy = make_strategy(strategy_name, seed, budget)
                repeat_dir = output / strategy_name / f"repeat-{repeat_index}"
                repeat_dir.mkdir(parents=True)
                history = []
                seen = set()
                wall_started = time.perf_counter()
                for evaluation_index in range(budget):
                    evaluation_dir = repeat_dir / f"evaluation-{evaluation_index + 1}"
                    try:
                        design = strategy.propose(history)
                        key = _key(design)
                        if key in seen:
                            record = {"status": "duplicate", "design": design.to_dict(),
                                      "evaluated": False}
                        else:
                            seen.add(key)
                            try:
                                record = screen_netgen(design, evaluation_dir, step_cache)
                                record["evaluated"] = True
                            except Exception as error:
                                record = {"status": "failed", "design": design.to_dict(),
                                          "error": str(error), "evaluated": True}
                                evaluation_dir.mkdir(parents=True, exist_ok=True)
                                write_json(evaluation_dir / "failure.json", record)
                    except Exception as error:
                        record = {"status": "failed", "design": None, "error": str(error),
                                  "evaluated": False}
                        evaluation_dir.mkdir(parents=True, exist_ok=True)
                        write_json(evaluation_dir / "failure.json", record)
                    history.append(record)
                    write_json(repeat_dir / f"evaluation-{evaluation_index + 1}.json",
                               _history_summary(record))
                screening_wall = time.perf_counter() - wall_started
                finalist = _select_finalist(history)
                finalist_hp = None
                if finalist is not None:
                    if finalist.name not in hp_cache:
                        hp_cache[finalist.name] = evaluate_netgen_candidate(
                            finalist, output / "high_precision" / finalist.name,
                            executable, timeout,
                        )
                    finalist_hp = hp_cache[finalist.name]
                metrics = _repeat_metrics(
                    history, screening_wall, finalist, finalist_hp
                )
                repeat_report = {
                    "seed": seed,
                    "metrics": metrics,
                    "history": [_history_summary(r) for r in history],
                }
                strategy_report["repeats"].append(repeat_report)
                write_json(repeat_dir / "report.json", repeat_report)
                print(f"{strategy_name} repeat {repeat_index} done", flush=True)
            strategy_report["aggregate"] = _aggregate(strategy_report["repeats"])

        # Comparison against Gmsh WP2 slots.
        slots = []
        for strategy_name in config["strategies"]:
            for index in range(len(config["seeds"])):
                netgen_metrics = report["strategies"][strategy_name]["repeats"][index]["metrics"]
                gmsh_metrics = gmsh_report["strategies"][strategy_name]["repeats"][index]["metrics"]
                netgen_design = netgen_metrics["finalist_design"] or {}
                gmsh_design = gmsh_metrics["finalist_design"] or {}
                mass_diff = None
                if netgen_design and gmsh_design:
                    mass_diff = abs(
                        float(netgen_design["mass_g"]) - float(gmsh_design["mass_g"])
                    ) / float(gmsh_design["mass_g"])
                slots.append({
                    "strategy": strategy_name,
                    "repeat": index + 1,
                    "netgen_finalist": netgen_design,
                    "gmsh_finalist": gmsh_design,
                    "same_design": bool(netgen_design) and (
                        (round(float(netgen_design["radius_mm"]), 6),
                         round(float(netgen_design["thickness_mm"]), 6))
                        == (round(float(gmsh_design["radius_mm"]), 6),
                            round(float(gmsh_design["thickness_mm"]), 6))
                    ),
                    "feasibility_agree": (
                        netgen_metrics["finalist_feasible"] == gmsh_metrics["finalist_feasible"]
                    ),
                    "mass_relative_diff": mass_diff,
                })
        agreements = sum(slot["feasibility_agree"] for slot in slots)
        mass_diffs = [s["mass_relative_diff"] for s in slots if s["mass_relative_diff"] is not None]
        median_mass_diff = float(np.median(mass_diffs)) if mass_diffs else None
        screening_ok = all(
            repeat["metrics"]["screening_failures"] == 0
            for strategy in report["strategies"].values()
            for repeat in strategy["repeats"]
        )
        report["comparison"] = {
            "slots": slots,
            "feasibility_agreements": agreements,
            "slots_compared": len(slots),
            "median_mass_relative_diff": median_mass_diff,
            "paired_vs_grid_lhs_mass_reduction": {
                name: _paired_statistics(
                    strategy["repeats"],
                    report["strategies"]["grid_lhs"]["repeats"],
                    "finalist_mass_reduction_fraction",
                )
                for name, strategy in report["strategies"].items()
                if name != "grid_lhs"
            },
        }
        report["gates"] = {
            "all_screening_pass": bool(screening_ok),
            "feasibility_agreement_at_least_8_of_9": agreements >= 8,
            "median_mass_diff_at_most_10pct": bool(
                median_mass_diff is not None and median_mass_diff <= 0.10
            ),
        }
        report["summary"] = {
            "wall_time_s": float(time.perf_counter() - started),
            "slots_compared": len(slots),
        }
        report["status"] = "passed" if all(report["gates"].values()) else "failed"
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        write_json(output / "report.json", report)
        write_sha256sums(output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ccx")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    try:
        report = run(args.output, ccx=args.ccx, timeout=args.timeout)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps({
        "status": report["status"],
        "gates": report.get("gates"),
        "comparison": {
            "agreements": report.get("comparison", {}).get("feasibility_agreements"),
            "median_mass_diff": report.get("comparison", {}).get("median_mass_relative_diff"),
            "slots": report.get("comparison", {}).get("slots"),
        },
    }, indent=2, allow_nan=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
