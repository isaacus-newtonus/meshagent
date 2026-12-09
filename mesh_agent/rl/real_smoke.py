"""Run a small real Gmsh mesh-decision experiment with independent acceptance."""

import json
from pathlib import Path

import numpy as np

from ..benchmarks.baselines import BayesianSearchBaseline, ExpertBaseline, FixedBaseline, RandomSearchBaseline
from ..benchmarks.catalog import BENCHMARK_TASKS, BenchmarkTask
from ..runtime.files import atomic_write_json
from ..tools import build_default_registry
from ..tools.base import ToolContext, file_hash
from .dqn import DQNConfig, QNetwork, evaluate_policy, train_dqn
from .env import CachedSkillEvaluator, MeshMeshEnv
from .task_sets import CONSTRAINED_RL_TASKS, LEGACY_REAL_SMOKE_TASKS


REAL_SMOKE_TASKS = LEGACY_REAL_SMOKE_TASKS

_ACCEPTANCE_METRICS = (
    "triangles",
    "min_shape_quality",
    "shape_quality_p05",
    "low_shape_quality_fraction",
    "inverted_triangles",
    "degenerate_triangles",
    "analytic_area_error_mm2",
)

BASELINE_NAMES = ("fixed", "expert", "random", "bayesian")
BASELINE_GENERATION_BUDGET = 3


def _mean(values):
    return float(np.mean(values)) if values else 0.0


def _aggregate_metrics(records):
    action_counts = {}
    for record in records:
        for action, count in record.get("action_counts", {}).items():
            action_counts[action] = action_counts.get(action, 0) + count
    return {
        "runs": len(records),
        "success_rate": _mean([record["success"] for record in records]),
        "mean_min_shape_quality": _mean([
            record["metrics"].get("min_shape_quality", 0.0) for record in records
        ]),
        "mean_low_quality_fraction": _mean([
            record["metrics"].get("low_shape_quality_fraction", 1.0) for record in records
        ]),
        "mean_triangles": _mean([record["metrics"].get("triangles", 0.0) for record in records]),
        "mean_generations": _mean([record["generations"] for record in records]),
        "max_generations": max((record["generations"] for record in records), default=0),
        "mean_reported_cost_s": _mean([record["cost_s"] for record in records]),
        "mean_invalid_actions": _mean([record.get("invalid_actions", 0) for record in records]),
        "action_counts": action_counts,
    }


def _aggregate_strategy(records):
    output = _aggregate_metrics(records)
    output["by_split"] = {
        split: _aggregate_metrics([record for record in records if record["split"] == split])
        for split in sorted({record["split"] for record in records})
    }
    output["by_task"] = {
        task_id: _aggregate_metrics([record for record in records if record["task_id"] == task_id])
        for task_id in sorted({record["task_id"] for record in records})
    }
    return output


def _rl_comparison_records(validation, test, tasks):
    split_by_task = {task.task_id: task.split for task in tasks}
    counts = {}
    records = []
    for evaluation in (validation, test):
        for record in evaluation["records"]:
            task_id = record["task_id"]
            counts[task_id] = counts.get(task_id, 0) + 1
            records.append({
                "strategy": "rl",
                "task_id": task_id,
                "split": split_by_task[task_id],
                "repeat": counts[task_id],
                "success": bool(record["success"]),
                "generations": int(record["steps"]),
                "cost_s": float(record["actual_cost_s"]),
                "metrics": record.get("metrics", {}),
                "invalid_actions": record.get("invalid_actions", 0),
                "actions": record.get("actions", []),
                "action_counts": record.get("action_counts", {}),
                "termination_reason": record.get("termination_reason"),
            })
    return records


def verify_committed_meshes(evaluator: CachedSkillEvaluator, output_path: Path) -> dict:
    """Reread every committed candidate and reapply its original constraints."""
    registry = build_default_registry()
    records = []
    for _, cached in sorted(evaluator.cache.items()):
        report_path = Path(cached["report"])
        if not report_path.is_file():
            continue
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report.get("status") != "passed":
            continue

        task = report["task"]
        mesh_path = report_path.parent / "mesh.msh"
        record = {
            "task_id": task["task_id"],
            "candidate_id": report.get("candidate_id"),
            "cached_status": cached.get("status"),
            "report_status": report.get("status"),
            "report": str(report_path),
            "mesh": str(mesh_path),
        }
        if not mesh_path.is_file():
            record.update({
                "independent_status": "missing_mesh",
                "matches_cached_status": False,
                "failures": ["Committed mesh.msh is missing"],
            })
            records.append(record)
            continue

        result = registry.invoke(
            "evaluate_mesh",
            {
                "mesh_path": "mesh.msh",
                "case": task["case"],
                "refine": task["refine"],
                "constraints": task["constraints"],
            },
            ToolContext(report_path.parent),
        )
        independent_report = result.data.get("report", {})
        metrics = independent_report.get("metrics", {})
        record.update({
            "independent_status": result.status,
            "matches_cached_status": result.status == cached.get("status"),
            "failures": independent_report.get("failures", []),
            "metrics": {name: metrics.get(name) for name in _ACCEPTANCE_METRICS},
            "mesh_sha256": file_hash(mesh_path),
        })
        records.append(record)

    mismatches = [record for record in records if not record["matches_cached_status"]]
    summary = {
        "status": "passed" if records and not mismatches else "failed",
        "committed_meshes": len(records),
        "verified": len(records),
        "mismatches": len(mismatches),
        "records": records,
    }
    if not records:
        summary["reason"] = "No committed mesh was available for independent acceptance"
    atomic_write_json(output_path, summary)
    return summary


def run_baseline_suite(tasks, output_dir: Path, *, seed: int, repeats: int) -> dict:
    records = []
    for name in BASELINE_NAMES:
        for task in tasks:
            for repeat in range(repeats):
                if name == "fixed":
                    baseline = FixedBaseline()
                elif name == "expert":
                    baseline = ExpertBaseline()
                elif name == "random":
                    baseline = RandomSearchBaseline(
                        seed=seed + repeat,
                        candidates=BASELINE_GENERATION_BUDGET,
                    )
                else:
                    baseline = BayesianSearchBaseline(
                        seed=seed + repeat,
                        candidates=BASELINE_GENERATION_BUDGET,
                    )
                workspace = output_dir / name / task.task_id / f"repeat-{repeat + 1:02d}"
                result = baseline.run(task, workspace)
                best = result.best_candidate or {}
                records.append({
                    "strategy": name,
                    "task_id": task.task_id,
                    "split": task.split,
                    "repeat": repeat + 1,
                    "success": result.status == "passed",
                    "generations": int(result.generations),
                    "cost_s": float(result.elapsed_s),
                    "metrics": best.get("metrics", {}),
                    "failure_type": result.failure_type,
                    "workspace": str(workspace),
                    "report_path": best.get("report_path"),
                })

    summary = {
        name: _aggregate_strategy([record for record in records if record["strategy"] == name])
        for name in BASELINE_NAMES
    }
    payload = {
        "generation_budget": BASELINE_GENERATION_BUDGET,
        "repeats": repeats,
        "tasks": [task.to_dict() for task in tasks],
        "summary": summary,
        "records": records,
        "notes": [
            "fixed uses one deterministic candidate within the 3-generation cap.",
            "expert may stop before using the full budget.",
            "random and bayesian use three candidates per task and repeat.",
        ],
    }
    atomic_write_json(output_dir / "baselines.json", payload)
    return payload


def run_real_smoke_experiment(
    output_dir: Path,
    *,
    seed: int = 1,
    episodes: int = 20,
    eval_episodes: int = 2,
    terminate_on_pass: bool = True,
    dqn_config: DQNConfig | None = None,
    tasks: tuple[BenchmarkTask, ...] | None = None,
) -> dict:
    if episodes <= 0:
        raise ValueError("episodes must be positive")
    if eval_episodes <= 0:
        raise ValueError("eval_episodes must be positive")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    tasks = tasks or REAL_SMOKE_TASKS
    if not tasks:
        raise ValueError("tasks must not be empty")
    evaluator = CachedSkillEvaluator(output_dir / "cache")
    train_tasks = tuple(task for task in tasks if task.split == "train")
    validation_tasks = tuple(task for task in tasks if task.split == "validation")
    test_tasks = tuple(task for task in tasks if task.split == "test")

    if dqn_config is not None and dqn_config.episodes != episodes:
        raise ValueError("dqn_config.episodes must match episodes")
    config = dqn_config or DQNConfig(
        episodes=episodes,
        hidden_size=32,
        buffer_size=1000,
        batch_size=16,
        target_update=25,
    )
    train_env = MeshMeshEnv(
        train_tasks,
        output_dir,
        seed=seed,
        evaluator=evaluator,
        terminate_on_pass=terminate_on_pass,
    )
    training = train_dqn(train_env, config, seed, output_dir / "training")
    network = QNetwork.load(
        output_dir / "training" / "q_network.npz",
        train_env.observation_space.shape[0],
        train_env.action_space.n,
        hidden_size=config.hidden_size,
    )

    validation_env = MeshMeshEnv(
        validation_tasks,
        output_dir,
        seed=seed,
        evaluator=evaluator,
        terminate_on_pass=terminate_on_pass,
    )
    validation = evaluate_policy(validation_env, network, eval_episodes)
    test_env = MeshMeshEnv(
        test_tasks,
        output_dir,
        seed=seed,
        evaluator=evaluator,
        terminate_on_pass=terminate_on_pass,
    )
    test = evaluate_policy(test_env, network, eval_episodes)

    evaluation_tasks = validation_tasks + test_tasks
    baselines = run_baseline_suite(
        evaluation_tasks,
        output_dir / "baselines",
        seed=seed,
        repeats=eval_episodes,
    )
    rl_records = _rl_comparison_records(validation, test, evaluation_tasks)
    comparison = {
        "generation_budget": BASELINE_GENERATION_BUDGET,
        "repeats": eval_episodes,
        "selection": "best_candidate" if not terminate_on_pass else "first_pass",
        "tasks": [task.to_dict() for task in evaluation_tasks],
        "rl": _aggregate_strategy(rl_records),
        "baselines": baselines["summary"],
        "notes": [
            "RL and baselines use the same validation/test tasks and repeat count.",
            "RL is capped at 3 generations per episode; fixed uses one candidate within that cap.",
            "RL cost is cache-miss candidate time; baseline cost is end-to-end baseline elapsed time.",
        ],
    }
    if not terminate_on_pass:
        comparison["notes"].insert(
            0,
            "RL continues after a passing candidate and reports the best legal candidate after the fixed horizon.",
        )
    atomic_write_json(output_dir / "comparison.json", comparison)
    acceptance = verify_committed_meshes(evaluator, output_dir / "independent_acceptance.json")

    atomic_write_json(output_dir / "validation.json", validation)
    atomic_write_json(output_dir / "test.json", test)
    atomic_write_json(output_dir / "tasks.json", [task.to_dict() for task in tasks])
    summary = {
        "scope": (
            "real gmsh best-candidate mesh decision"
            if not terminate_on_pass
            else "real gmsh mesh decision smoke"
        ),
        "status": "completed",
        "seed": seed,
        "config": {
            "episodes": episodes,
            "eval_episodes": eval_episodes,
            "generation_budget": BASELINE_GENERATION_BUDGET,
            "terminate_on_pass": terminate_on_pass,
            "dqn": config.to_dict(),
        },
        "training": training,
        "validation": validation,
        "test": test,
        "comparison": comparison,
        "evaluator": {
            "scope": "rl",
            "model": "cached-skill-v1",
            "cache_size": len(evaluator.cache),
            "evaluations": evaluator.evaluations,
            "cache_hits": evaluator.cache_hits,
            "actual_candidate_cost_s": (
                training["actual_candidate_cost_s"]
                + sum(record["actual_cost_s"] for record in validation["records"])
                + sum(record["actual_cost_s"] for record in test["records"])
            ),
        },
        "independent_acceptance": acceptance,
        "limitations": [
            "This is a small smoke experiment, not the frozen Phase 5 benchmark.",
            "Use mesh-train-rl for multi-seed training and ablations.",
        ],
    }
    atomic_write_json(output_dir / "summary.json", summary)
    return summary


def run_best_candidate_experiment(
    output_dir: Path,
    *,
    seeds: tuple[int, ...] = (1, 7, 42),
    episodes: int = 300,
    eval_episodes: int = 10,
    tasks: tuple[BenchmarkTask, ...] | None = None,
) -> dict:
    if not seeds:
        raise ValueError("seeds must not be empty")
    if len(set(seeds)) != len(seeds):
        raise ValueError("seeds must be unique")
    if episodes <= 0:
        raise ValueError("episodes must be positive")
    if eval_episodes <= 0:
        raise ValueError("eval_episodes must be positive")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    tasks = tasks or REAL_SMOKE_TASKS
    if not tasks:
        raise ValueError("tasks must not be empty")
    evaluation_tasks = tuple(
        task for task in tasks if task.split in {"validation", "test"}
    )
    seed_results = []
    rl_records = []
    baseline_records = []
    acceptance_by_seed = {}
    total_training_cost_s = 0.0

    for seed in seeds:
        seed_dir = output_dir / "seeds" / str(seed)
        summary = run_real_smoke_experiment(
            seed_dir,
            seed=seed,
            episodes=episodes,
            eval_episodes=eval_episodes,
            terminate_on_pass=False,
            dqn_config=DQNConfig(episodes=episodes),
            tasks=tasks,
        )
        seed_rl_records = _rl_comparison_records(
            summary["validation"], summary["test"], evaluation_tasks
        )
        seed_baseline_payload = json.loads(
            (seed_dir / "baselines" / "baselines.json").read_text(encoding="utf-8")
        )
        seed_baseline_records = seed_baseline_payload["records"]
        for record in seed_rl_records:
            record["seed"] = seed
        for record in seed_baseline_records:
            record["seed"] = seed
        rl_records.extend(seed_rl_records)
        baseline_records.extend(seed_baseline_records)

        acceptance = summary["independent_acceptance"]
        acceptance_by_seed[str(seed)] = {
            key: value for key, value in acceptance.items() if key != "records"
        }
        total_training_cost_s += summary["training"]["actual_candidate_cost_s"]
        seed_results.append({
            "seed": seed,
            "training": summary["training"],
            "validation": summary["validation"]["tasks"],
            "test": summary["test"]["tasks"],
            "independent_acceptance": acceptance_by_seed[str(seed)],
            "summary": str(seed_dir / "summary.json"),
        })

    comparison = {
        "scope": "fixed 3-generation best-candidate",
        "generation_budget": BASELINE_GENERATION_BUDGET,
        "seeds": list(seeds),
        "episodes_per_seed": episodes,
        "repeats_per_task": eval_episodes,
        "tasks": [task.to_dict() for task in evaluation_tasks],
        "rl": _aggregate_strategy(rl_records),
        "baselines": {
            name: _aggregate_strategy([
                record for record in baseline_records if record["strategy"] == name
            ])
            for name in BASELINE_NAMES
        },
        "by_seed": {
            str(seed): {
                "rl": _aggregate_strategy([
                    record for record in rl_records if record["seed"] == seed
                ]),
                "baselines": {
                    name: _aggregate_strategy([
                        record for record in baseline_records
                        if record["seed"] == seed and record["strategy"] == name
                    ])
                    for name in BASELINE_NAMES
                },
            }
            for seed in seeds
        },
        "notes": [
            "Every RL episode uses up to 3 valid generations and reports its best legal candidate.",
            "Passing candidates do not terminate the episode; stop is masked during the fixed horizon.",
            "Baselines use the same validation/test tasks and repeat count.",
            "fixed uses one candidate within the cap; random and bayesian use three; expert may stop early.",
        ],
    }
    acceptance = {
        "status": (
            "passed"
            if acceptance_by_seed
            and all(item["status"] == "passed" for item in acceptance_by_seed.values())
            else "failed"
        ),
        "committed_meshes": sum(item["committed_meshes"] for item in acceptance_by_seed.values()),
        "verified": sum(item["verified"] for item in acceptance_by_seed.values()),
        "mismatches": sum(item["mismatches"] for item in acceptance_by_seed.values()),
        "by_seed": acceptance_by_seed,
    }
    summary = {
        "scope": "fixed 3-generation best-candidate mesh RL experiment",
        "status": "completed",
        "config": {
            "seeds": list(seeds),
            "episodes_per_seed": episodes,
            "eval_episodes_per_task": eval_episodes,
            "generation_budget": BASELINE_GENERATION_BUDGET,
            "selection": "best_candidate",
        },
        "comparison": comparison,
        "seed_results": seed_results,
        "independent_acceptance": acceptance,
        "training_cost": {
            "actual_candidate_cost_s": total_training_cost_s,
            "note": "Sum of RL cache-miss candidate time across seeds; baseline costs are reported separately.",
        },
        "limitations": [
            "This experiment covers the smoke task subset, not every Phase 4 geometry.",
            "Baseline elapsed time and RL cache-miss candidate time are not identical cost definitions.",
        ],
    }
    atomic_write_json(output_dir / "comparison.json", comparison)
    atomic_write_json(output_dir / "summary.json", summary)
    return summary
