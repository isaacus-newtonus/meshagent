"""Reward/state 2x2 ablation for fixed-budget mesh reinforcement learning."""

import json
from pathlib import Path

import numpy as np

from ..benchmarks.catalog import BenchmarkTask
from ..runtime.files import atomic_write_json
from .dqn import DQNConfig, QNetwork, evaluate_policy, train_dqn
from .env import CachedSkillEvaluator, MeshMeshEnv, STATE_DIM, STATE_DIM_WITH_BEST
from .real_smoke import (
    BASELINE_GENERATION_BUDGET,
    BASELINE_NAMES,
    REAL_SMOKE_TASKS,
    _aggregate_strategy,
    _rl_comparison_records,
    run_baseline_suite,
    verify_committed_meshes,
)


ABLATION_GROUPS = {
    "A": {"reward_mode": "incremental", "include_best_state": False},
    "B": {"reward_mode": "terminal_best", "include_best_state": False},
    "C": {"reward_mode": "incremental", "include_best_state": True},
    "D": {"reward_mode": "terminal_best", "include_best_state": True},
}


def _group_definition(group: str) -> dict:
    options = ABLATION_GROUPS[group]
    return {
        **options,
        "observation_dim": STATE_DIM_WITH_BEST if options["include_best_state"] else STATE_DIM,
    }


def run_reward_state_ablation(
    output_dir: Path,
    *,
    seeds: tuple[int, ...] = (1, 7, 42),
    episodes: int = 300,
    eval_episodes: int = 30,
    groups: tuple[str, ...] = tuple(ABLATION_GROUPS),
    tasks: tuple[BenchmarkTask, ...] | None = None,
) -> dict:
    if not seeds:
        raise ValueError("seeds must not be empty")
    if len(set(seeds)) != len(seeds):
        raise ValueError("seeds must be unique")
    if not groups:
        raise ValueError("groups must not be empty")
    if len(set(groups)) != len(groups):
        raise ValueError("groups must be unique")
    unknown = sorted(set(groups) - set(ABLATION_GROUPS))
    if unknown:
        raise ValueError(f"Unknown ablation groups: {unknown}")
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
    evaluation_tasks = tuple(
        task for task in tasks if task.split in {"validation", "test"}
    )
    validation_tasks = tuple(task for task in evaluation_tasks if task.split == "validation")
    test_tasks = tuple(task for task in evaluation_tasks if task.split == "test")

    records = []
    run_summaries = []
    total_training_cost_s = 0.0
    for group in groups:
        options = ABLATION_GROUPS[group]
        for seed in seeds:
            run_dir = output_dir / "groups" / group / "seeds" / str(seed)
            config = DQNConfig(episodes=episodes)
            train_env = MeshMeshEnv(
                train_tasks,
                run_dir,
                seed=seed,
                evaluator=evaluator,
                terminate_on_pass=False,
                reward_mode=options["reward_mode"],
                include_best_state=options["include_best_state"],
            )
            training = train_dqn(train_env, config, seed, run_dir / "training")
            network = QNetwork.load(
                run_dir / "training" / "q_network.npz",
                train_env.observation_space.shape[0],
                train_env.action_space.n,
                hidden_size=config.hidden_size,
            )
            validation_env = MeshMeshEnv(
                validation_tasks,
                run_dir,
                seed=seed,
                evaluator=evaluator,
                terminate_on_pass=False,
                reward_mode=options["reward_mode"],
                include_best_state=options["include_best_state"],
            )
            validation = evaluate_policy(validation_env, network, eval_episodes)
            test_env = MeshMeshEnv(
                test_tasks,
                run_dir,
                seed=seed,
                evaluator=evaluator,
                terminate_on_pass=False,
                reward_mode=options["reward_mode"],
                include_best_state=options["include_best_state"],
            )
            test = evaluate_policy(test_env, network, eval_episodes)
            run_records = _rl_comparison_records(validation, test, evaluation_tasks)
            for record in run_records:
                record.update({
                    "group": group,
                    "seed": seed,
                    "reward_mode": options["reward_mode"],
                    "include_best_state": options["include_best_state"],
                    "observation_dim": train_env.observation_space.shape[0],
                })
            records.extend(run_records)
            total_training_cost_s += training["actual_candidate_cost_s"]
            atomic_write_json(run_dir / "validation.json", validation)
            atomic_write_json(run_dir / "test.json", test)
            run_summary = {
                "group": group,
                "seed": seed,
                "config": {
                    "episodes": episodes,
                    "eval_episodes": eval_episodes,
                    "generation_budget": BASELINE_GENERATION_BUDGET,
                    "terminate_on_pass": False,
                    **options,
                    "observation_dim": train_env.observation_space.shape[0],
                    "dqn": config.to_dict(),
                },
                "training": training,
                "validation": validation["tasks"],
                "test": test["tasks"],
            }
            atomic_write_json(run_dir / "summary.json", run_summary)
            run_summaries.append({
                "group": group,
                "seed": seed,
                "summary": str(run_dir / "summary.json"),
                "training": training,
            })

    baselines = run_baseline_suite(
        evaluation_tasks,
        output_dir / "baselines",
        seed=1,
        repeats=eval_episodes,
    )
    baseline_records = baselines["records"]
    group_summary = {
        group: _aggregate_strategy([record for record in records if record["group"] == group])
        for group in groups
    }
    baseline_summary = {
        name: _aggregate_strategy([
            record for record in baseline_records if record["strategy"] == name
        ])
        for name in BASELINE_NAMES
    }
    by_seed = {
        str(seed): {
            group: _aggregate_strategy([
                record for record in records
                if record["seed"] == seed and record["group"] == group
            ])
            for group in groups
        }
        for seed in seeds
    }
    for group in groups:
        quality_values = [
            by_seed[str(seed)][group]["mean_min_shape_quality"] for seed in seeds
        ]
        group_summary[group]["seed_quality_values"] = quality_values
        group_summary[group]["seed_quality_std"] = float(np.std(quality_values))

    paired_vs_a = {}
    if "A" in group_summary:
        for group in groups:
            if group == "A":
                continue
            paired_vs_a[group] = {
                "delta_success_rate_vs_A": (
                    group_summary[group]["success_rate"] - group_summary["A"]["success_rate"]
                ),
                "delta_mean_min_shape_quality_vs_A": (
                    group_summary[group]["mean_min_shape_quality"]
                    - group_summary["A"]["mean_min_shape_quality"]
                ),
                "delta_mean_triangles_vs_A": (
                    group_summary[group]["mean_triangles"] - group_summary["A"]["mean_triangles"]
                ),
                "delta_mean_generations_vs_A": (
                    group_summary[group]["mean_generations"] - group_summary["A"]["mean_generations"]
                ),
            }

    comparison = {
        "scope": "reward x state 2x2 ablation",
        "generation_budget": BASELINE_GENERATION_BUDGET,
        "seeds": list(seeds),
        "episodes_per_seed": episodes,
        "repeats_per_task": eval_episodes,
        "tasks": [task.to_dict() for task in evaluation_tasks],
        "group_definitions": {group: _group_definition(group) for group in groups},
        "groups": group_summary,
        "baselines": baseline_summary,
        "by_seed": by_seed,
        "paired_vs_A": paired_vs_a,
        "notes": [
            "All RL groups use the same fixed 3-generation horizon and action masking.",
            "Groups share one real mesh cache; cache hits still consume logical generation budget.",
            "A is the control group with incremental reward and the original 26-dimensional state.",
            "B changes only the reward; C changes only the state; D changes both.",
        ],
    }
    acceptance = verify_committed_meshes(evaluator, output_dir / "independent_acceptance.json")
    summary = {
        "scope": "reward x state 2x2 mesh RL ablation",
        "status": "completed",
        "config": {
            "seeds": list(seeds),
            "episodes_per_seed": episodes,
            "eval_episodes_per_task": eval_episodes,
            "generation_budget": BASELINE_GENERATION_BUDGET,
            "selection": "best_candidate",
            "groups": list(groups),
        },
        "comparison": comparison,
        "runs": run_summaries,
        "cache": {
            "cache_size": len(evaluator.cache),
            "evaluations": evaluator.evaluations,
            "cache_hits": evaluator.cache_hits,
        },
        "training_cost": {
            "actual_candidate_cost_s": total_training_cost_s,
            "note": "Shared cache-miss candidate time across all RL groups and seeds.",
        },
        "independent_acceptance": acceptance,
        "limitations": [
            "This ablation covers the smoke task subset, not every Phase 4 geometry.",
            "Baseline elapsed time and RL cache-miss candidate time are not identical cost definitions.",
        ],
    }
    atomic_write_json(output_dir / "groups.json", comparison["group_definitions"])
    atomic_write_json(output_dir / "comparison.json", comparison)
    atomic_write_json(output_dir / "summary.json", summary)
    return summary
