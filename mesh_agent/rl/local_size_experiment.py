"""Local-size strategy ablation for narrow-gap mesh reinforcement learning."""

import json
from pathlib import Path

import numpy as np

from ..benchmarks.catalog import BenchmarkTask
from ..runtime.files import atomic_write_json
from .dqn import DQNConfig, QNetwork, evaluate_policy, train_dqn
from .env import CachedSkillEvaluator, MeshMeshEnv
from .real_smoke import (
    BASELINE_GENERATION_BUDGET,
    _aggregate_strategy,
    _rl_comparison_records,
    verify_committed_meshes,
)
from .stability import GROUP_C_CONFIG, STABILITY_VARIANTS, _tail_metrics
from .task_sets import CURRICULUM_STAGES, CURRICULUM_V2_RL_TASKS


LOCAL_SIZE_VARIANTS = {
    "control": {"reward_profile": "balanced", "local_first": False},
    "quality_reward": {"reward_profile": "quality", "local_first": False},
    "local_first": {"reward_profile": "balanced", "local_first": True},
    "quality_local_first": {"reward_profile": "quality", "local_first": True},
}


def run_local_size_experiment(
    output_dir: Path,
    *,
    seeds: tuple[int, ...] = (1, 7, 42, 123, 2024),
    episodes: int = 1000,
    eval_episodes: int = 30,
    variants: tuple[str, ...] = tuple(LOCAL_SIZE_VARIANTS),
    tasks: tuple[BenchmarkTask, ...] | None = None,
    curriculum_stages: tuple[tuple[float, tuple[BenchmarkTask, ...]], ...] | None = None,
    extended_action_grid: bool = False,
) -> dict:
    if not seeds:
        raise ValueError("seeds must not be empty")
    if len(set(seeds)) != len(seeds):
        raise ValueError("seeds must be unique")
    if not variants:
        raise ValueError("variants must not be empty")
    if len(set(variants)) != len(variants):
        raise ValueError("variants must be unique")
    unknown = sorted(set(variants) - set(LOCAL_SIZE_VARIANTS))
    if unknown:
        raise ValueError(f"Unknown local-size variants: {unknown}")
    if episodes <= 0:
        raise ValueError("episodes must be positive")
    if eval_episodes <= 0:
        raise ValueError("eval_episodes must be positive")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    tasks = tasks or CURRICULUM_V2_RL_TASKS
    curriculum_stages = curriculum_stages or CURRICULUM_STAGES
    evaluator = CachedSkillEvaluator(output_dir / "cache")
    train_tasks = tuple(task for task in tasks if task.split == "train")
    evaluation_tasks = tuple(task for task in tasks if task.split in {"validation", "test"})
    validation_tasks = tuple(task for task in evaluation_tasks if task.split == "validation")
    test_tasks = tuple(task for task in evaluation_tasks if task.split == "test")

    records = []
    run_summaries = []
    total_training_cost_s = 0.0
    for variant in variants:
        env_options = LOCAL_SIZE_VARIANTS[variant]
        for seed in seeds:
            run_dir = output_dir / "variants" / variant / "seeds" / str(seed)
            config = DQNConfig(episodes=episodes, **STABILITY_VARIANTS["slow_target"])
            train_env = MeshMeshEnv(
                train_tasks,
                run_dir,
                seed=seed,
                evaluator=evaluator,
                **GROUP_C_CONFIG,
                **env_options,
                extended_action_grid=extended_action_grid,
            )
            training = train_dqn(
                train_env,
                config,
                seed,
                run_dir / "training",
                curriculum=curriculum_stages,
            )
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
                **GROUP_C_CONFIG,
                **env_options,
                extended_action_grid=extended_action_grid,
            )
            validation = evaluate_policy(validation_env, network, eval_episodes)
            test_env = MeshMeshEnv(
                test_tasks,
                run_dir,
                seed=seed,
                evaluator=evaluator,
                **GROUP_C_CONFIG,
                **env_options,
                extended_action_grid=extended_action_grid,
            )
            test = evaluate_policy(test_env, network, eval_episodes)
            run_records = _rl_comparison_records(validation, test, evaluation_tasks)
            for record in run_records:
                record.update({
                    "variant": variant,
                    "seed": seed,
                    **env_options,
                })
            records.extend(run_records)
            tail = _tail_metrics(run_dir / "training" / "learning_curve.jsonl")
            total_training_cost_s += training["actual_candidate_cost_s"]
            atomic_write_json(run_dir / "validation.json", validation)
            atomic_write_json(run_dir / "test.json", test)
            run_summary = {
                "variant": variant,
                "seed": seed,
                "config": {
                    "episodes": episodes,
                    "eval_episodes": eval_episodes,
                    "generation_budget": BASELINE_GENERATION_BUDGET,
                    **GROUP_C_CONFIG,
                    **env_options,
                    "extended_action_grid": extended_action_grid,
                    "dqn": config.to_dict(),
                    "curriculum": training.get("curriculum"),
                },
                "training": training,
                "tail_metrics": tail,
                "validation": validation["tasks"],
                "test": test["tasks"],
            }
            atomic_write_json(run_dir / "summary.json", run_summary)
            run_summaries.append({
                "variant": variant,
                "seed": seed,
                "summary": str(run_dir / "summary.json"),
                "training": training,
                "tail_metrics": tail,
            })

    variant_summary = {
        variant: _aggregate_strategy([
            record for record in records if record["variant"] == variant
        ])
        for variant in variants
    }
    by_seed = {
        str(seed): {
            variant: _aggregate_strategy([
                record for record in records
                if record["seed"] == seed and record["variant"] == variant
            ])
            for variant in variants
        }
        for seed in seeds
    }
    for variant in variants:
        quality_values = [
            by_seed[str(seed)][variant]["mean_min_shape_quality"] for seed in seeds
        ]
        triangle_values = [by_seed[str(seed)][variant]["mean_triangles"] for seed in seeds]
        tail_runs = [run for run in run_summaries if run["variant"] == variant]
        variant_summary[variant].update({
            "seed_quality_values": quality_values,
            "seed_quality_std": float(np.std(quality_values)),
            "seed_quality_min": float(np.min(quality_values)),
            "seed_quality_max": float(np.max(quality_values)),
            "seed_triangle_std": float(np.std(triangle_values)),
            "tail_return_mean": float(np.mean([run["tail_metrics"]["tail_return_mean"] for run in tail_runs])),
            "tail_return_seed_std": float(np.std([run["tail_metrics"]["tail_return_mean"] for run in tail_runs])),
            "tail_success_rate": float(np.mean([run["tail_metrics"]["tail_success_rate"] for run in tail_runs])),
        })

    paired_vs_control = {}
    if "control" in variant_summary:
        for variant in variants:
            if variant == "control":
                continue
            paired_vs_control[variant] = {
                "delta_success_rate": (
                    variant_summary[variant]["success_rate"] - variant_summary["control"]["success_rate"]
                ),
                "delta_mean_min_shape_quality": (
                    variant_summary[variant]["mean_min_shape_quality"]
                    - variant_summary["control"]["mean_min_shape_quality"]
                ),
                "delta_seed_quality_std": (
                    variant_summary[variant]["seed_quality_std"]
                    - variant_summary["control"]["seed_quality_std"]
                ),
                "delta_mean_triangles": (
                    variant_summary[variant]["mean_triangles"] - variant_summary["control"]["mean_triangles"]
                ),
                "delta_tail_success_rate": (
                    variant_summary[variant]["tail_success_rate"] - variant_summary["control"]["tail_success_rate"]
                ),
            }

    comparison = {
        "scope": "local-size strategy ablation",
        "base_config": GROUP_C_CONFIG,
        "generation_budget": BASELINE_GENERATION_BUDGET,
        "extended_action_grid": extended_action_grid,
        "seeds": list(seeds),
        "episodes_per_seed": episodes,
        "repeats_per_task": eval_episodes,
        "tasks": [task.to_dict() for task in evaluation_tasks],
        "variant_definitions": LOCAL_SIZE_VARIANTS,
        "variants": variant_summary,
        "by_seed": by_seed,
        "paired_vs_control": paired_vs_control,
        "notes": [
            "All variants use group C, slow_target, curriculum stages, and a fixed 3-generation horizon.",
            "quality_reward increases quality weights; local_first restricts the first action to local-size changes.",
            "Variants share one real mesh cache; action_counts are summed over all evaluation episodes.",
        ],
    }
    acceptance = verify_committed_meshes(evaluator, output_dir / "independent_acceptance.json")
    summary = {
        "scope": "local-size strategy mesh RL experiment",
        "status": "completed",
        "config": {
            "seeds": list(seeds),
            "episodes_per_seed": episodes,
            "eval_episodes_per_task": eval_episodes,
            "generation_budget": BASELINE_GENERATION_BUDGET,
            "extended_action_grid": extended_action_grid,
            **GROUP_C_CONFIG,
            "dqn_variant": "slow_target",
            "variants": list(variants),
            "curriculum": [
                {"fraction": fraction, "tasks": [task.task_id for task in tasks]}
                for fraction, tasks in curriculum_stages
            ],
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
            "note": "Shared cache-miss candidate time across all variants and seeds.",
        },
        "independent_acceptance": acceptance,
        "limitations": [
            "This experiment covers the curriculum task subset, not every Phase 4 geometry.",
            "The unseen test threshold is frozen before the experiment and must not be retuned on results.",
        ],
    }
    atomic_write_json(output_dir / "variants.json", comparison["variant_definitions"])
    atomic_write_json(output_dir / "comparison.json", comparison)
    atomic_write_json(output_dir / "summary.json", summary)
    return summary
