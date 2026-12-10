"""Decisive new-geometry-family transfer test for the extended-grid RL policy.

The quality_reward policy is trained exactly as in the extended-grid formal
experiment (curriculum v3 train tasks only) and evaluated, without any
fine-tuning, on the never-trained triple-hole family. The decisive gate
(configs/rl/transfer_protocol.json) requires RL with first-pass stopping to
beat the expert baseline on BOTH mean quality and mean generations at no
success-rate loss.
"""

from pathlib import Path

import numpy as np

from ..benchmarks.catalog import BenchmarkTask
from ..runtime.files import atomic_write_json
from .dqn import DQNConfig, QNetwork, train_dqn
from .early_stopping import (
    EARLY_STOPPING_VARIANTS,
    ENV_OPTIONS,
    _extra_aggregates,
    _paired_deltas,
    _stopping_comparison_records,
    evaluate_policy_with_stopping,
)
from .env import CachedSkillEvaluator, MeshMeshEnv
from .real_smoke import (
    BASELINE_GENERATION_BUDGET,
    _aggregate_strategy,
    run_baseline_suite,
    verify_committed_meshes,
)
from .stability import STABILITY_VARIANTS, _tail_metrics
from .task_sets import CURRICULUM_STAGES, CURRICULUM_V3_RL_TASKS, TRIPLE_HOLE_TRANSFER_TASKS


def transfer_gate(rl_first_pass: dict, expert: dict) -> dict:
    """Frozen decisive gate: RL first-pass must beat expert on quality AND generations."""
    checks = {
        "success_rate_not_below_expert": (
            rl_first_pass.get("success_rate", 0.0) >= expert.get("success_rate", 0.0)
        ),
        "mean_min_shape_quality_strictly_above_expert": (
            rl_first_pass.get("mean_min_shape_quality", 0.0)
            > expert.get("mean_min_shape_quality", 0.0)
        ),
        "mean_generations_strictly_below_expert": (
            rl_first_pass.get("mean_generations", float("inf"))
            < expert.get("mean_generations", float("inf"))
        ),
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "rl_first_pass": {
            "success_rate": rl_first_pass.get("success_rate"),
            "mean_min_shape_quality": rl_first_pass.get("mean_min_shape_quality"),
            "mean_generations": rl_first_pass.get("mean_generations"),
        },
        "expert": {
            "success_rate": expert.get("success_rate"),
            "mean_min_shape_quality": expert.get("mean_min_shape_quality"),
            "mean_generations": expert.get("mean_generations"),
        },
    }


def run_transfer_experiment(
    output_dir: Path,
    *,
    seeds: tuple[int, ...] = (1, 7, 42, 123, 2024),
    episodes: int = 1000,
    eval_episodes: int = 30,
    baseline_repeats: int | None = None,
    tasks: tuple[BenchmarkTask, ...] | None = None,
    curriculum_stages: tuple[tuple[float, tuple[BenchmarkTask, ...]], ...] | None = None,
    extended_action_grid: bool = True,
) -> dict:
    if not extended_action_grid:
        raise ValueError("transfer experiment requires extended_action_grid=True")
    if not seeds:
        raise ValueError("seeds must not be empty")
    if len(set(seeds)) != len(seeds):
        raise ValueError("seeds must be unique")
    if episodes <= 0:
        raise ValueError("episodes must be positive")
    if eval_episodes <= 0:
        raise ValueError("eval_episodes must be positive")
    if baseline_repeats is not None and baseline_repeats <= 0:
        raise ValueError("baseline_repeats must be positive")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    tasks = tasks or TRIPLE_HOLE_TRANSFER_TASKS
    curriculum_stages = curriculum_stages or CURRICULUM_STAGES
    baseline_repeats = baseline_repeats or eval_episodes
    evaluator = CachedSkillEvaluator(output_dir / "cache")
    train_tasks = tuple(task for task in CURRICULUM_V3_RL_TASKS if task.split == "train")

    rl_variants = ("fixed_3", "first_pass")
    records_by_variant = {f"rl_{variant}": [] for variant in rl_variants}
    run_summaries = []
    total_training_cost_s = 0.0
    for seed in seeds:
        run_dir = output_dir / "seeds" / str(seed)
        config = DQNConfig(episodes=episodes, **STABILITY_VARIANTS["slow_target"])
        train_env = MeshMeshEnv(
            train_tasks,
            run_dir,
            seed=seed,
            evaluator=evaluator,
            **ENV_OPTIONS,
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
        total_training_cost_s += training["actual_candidate_cost_s"]
        tail = _tail_metrics(run_dir / "training" / "learning_curve.jsonl")
        seed_variant_summaries = {}
        for variant in rl_variants:
            rule = EARLY_STOPPING_VARIANTS[variant]
            variant_dir = run_dir / variant
            eval_env = MeshMeshEnv(
                tasks,
                variant_dir,
                seed=seed,
                evaluator=evaluator,
                **ENV_OPTIONS,
                extended_action_grid=extended_action_grid,
            )
            evaluation = evaluate_policy_with_stopping(eval_env, network, rule, eval_episodes)
            atomic_write_json(variant_dir / "test.json", evaluation)
            records = _stopping_comparison_records([evaluation], tasks)
            for record in records:
                record.update({"variant": variant, "seed": seed})
            records_by_variant[f"rl_{variant}"].extend(records)
            seed_variant_summaries[variant] = evaluation["tasks"]
        run_summary = {
            "seed": seed,
            "config": {
                "episodes": episodes,
                "eval_episodes": eval_episodes,
                "generation_budget": BASELINE_GENERATION_BUDGET,
                **ENV_OPTIONS,
                "extended_action_grid": extended_action_grid,
                "dqn": config.to_dict(),
                "curriculum": training.get("curriculum"),
            },
            "training": training,
            "tail_metrics": tail,
            "transfer_variants": seed_variant_summaries,
        }
        atomic_write_json(run_dir / "summary.json", run_summary)
        run_summaries.append({
            "seed": seed,
            "summary": str(run_dir / "summary.json"),
            "training": training,
            "tail_metrics": tail,
        })

    baselines_payload = run_baseline_suite(
        tasks, output_dir / "baselines", seed=1, repeats=baseline_repeats
    )
    baseline_records = baselines_payload["records"]

    strategies = {}
    for name, records in records_by_variant.items():
        summary = _aggregate_strategy(records)
        summary.update(_extra_aggregates(records))
        quality_values = [
            _aggregate_strategy([
                record for record in records if record["seed"] == seed
            ])["mean_min_shape_quality"]
            for seed in seeds
        ]
        generation_values = [
            _aggregate_strategy([
                record for record in records if record["seed"] == seed
            ])["mean_generations"]
            for seed in seeds
        ]
        summary.update({
            "seed_quality_values": quality_values,
            "seed_quality_std": float(np.std(quality_values)),
            "seed_generation_values": generation_values,
            "seed_generation_std": float(np.std(generation_values)),
        })
        strategies[name] = summary
    for name in ("fixed", "expert", "random", "bayesian"):
        strategies[name] = _aggregate_strategy([
            record for record in baseline_records if record["strategy"] == name
        ])

    paired = _paired_deltas(
        {variant: records_by_variant[f"rl_{variant}"] for variant in rl_variants},
        control="fixed_3",
    )
    gate = transfer_gate(strategies["rl_first_pass"], strategies["expert"]) \
        if "expert" in strategies else {}
    comparison = {
        "scope": "new-geometry-family transfer test (triple-hole, never trained)",
        "generation_budget": BASELINE_GENERATION_BUDGET,
        "extended_action_grid": extended_action_grid,
        "seeds": list(seeds),
        "episodes_per_seed": episodes,
        "repeats_per_task": eval_episodes,
        "baseline_repeats": baseline_repeats,
        "tasks": [task.to_dict() for task in tasks],
        "training_tasks": [task.task_id for task in train_tasks],
        "strategies": strategies,
        "by_seed": {
            str(seed): {
                name: _aggregate_strategy([
                    record for record in records if record["seed"] == seed
                ])
                for name, records in records_by_variant.items()
            }
            for seed in seeds
        },
        "paired_rl_vs_fixed_3": paired,
        "gate": gate,
        "gate_definition": {
            "protocol": "configs/rl/transfer_protocol.json",
            "decisive_strategy": "rl_first_pass vs expert on pooled transfer tasks",
            "checks": [
                "success_rate_not_below_expert",
                "mean_min_shape_quality_strictly_above_expert",
                "mean_generations_strictly_below_expert",
            ],
        },
        "notes": [
            "The RL policy is trained only on curriculum-v3 train tasks (rectangle/single-hole/narrow-gap); triple-hole transfer tasks appear in no training or selection split.",
            "Task thresholds (700 triangles, min quality 0.65) were frozen from a feasibility pilot (expert + grid enumeration) before any RL evaluation on this family.",
            "Deterministic greedy RL evaluation makes repeats within (seed, task) identical; distinct RL trajectories number seeds x tasks. Expert/fixed baseline repeats are likewise identical.",
            "RL and baseline wall-clock costs use different definitions (cache-miss candidate time vs end-to-end elapsed); generations are the primary budget metric.",
        ],
    }
    acceptance = verify_committed_meshes(evaluator, output_dir / "independent_acceptance.json")
    summary = {
        "scope": "extended-grid mesh RL new-geometry transfer test",
        "status": "completed",
        "config": {
            "seeds": list(seeds),
            "episodes_per_seed": episodes,
            "eval_episodes_per_task": eval_episodes,
            "baseline_repeats": baseline_repeats,
            "generation_budget": BASELINE_GENERATION_BUDGET,
            "extended_action_grid": extended_action_grid,
            **ENV_OPTIONS,
            "dqn_variant": "slow_target",
            "protocol": "configs/rl/transfer_protocol.json",
            "curriculum": [
                {"fraction": fraction, "tasks": [task.task_id for task in stage_tasks]}
                for fraction, stage_tasks in curriculum_stages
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
            "note": "Shared cache-miss candidate time across all seeds.",
        },
        "independent_acceptance": acceptance,
        "limitations": [
            "Transfer is tested on one new family (triple-hole, three geometries); pass/fail does not generalise to other unseen families without further tests.",
            "Effective distinct RL trajectories number seeds x tasks because greedy evaluation is deterministic.",
        ],
    }
    atomic_write_json(output_dir / "comparison.json", comparison)
    atomic_write_json(output_dir / "summary.json", summary)
    return summary
