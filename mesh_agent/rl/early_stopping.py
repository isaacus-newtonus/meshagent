"""Early-stopping pilot on the extended action grid (FOLLOWUP_PROTOCOLS P4).

One trained policy per seed is evaluated under several external stopping
wrappers. The environment stop action stays masked (``terminate_on_pass=False``,
as in the extended-grid formal experiment); the wrapper decides after each
generation, from the observed candidate trajectory, whether to stop and report
the best-so-far candidate. See ``configs/rl/early_stopping_protocol.json``.
"""

from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from ..benchmarks.catalog import BenchmarkTask
from ..runtime.files import atomic_write_json
from .dqn import DQNConfig, QNetwork, train_dqn
from .env import CachedSkillEvaluator, MeshMeshEnv
from .real_smoke import (
    BASELINE_GENERATION_BUDGET,
    _aggregate_strategy,
    verify_committed_meshes,
)
from .stability import GROUP_C_CONFIG, STABILITY_VARIANTS, _tail_metrics
from .task_sets import CURRICULUM_STAGES, CURRICULUM_V3_RL_TASKS


@dataclass(frozen=True)
class EarlyStopRule:
    stop_on_first_pass: bool = False
    value_threshold: float | None = None
    marginal_epsilon: float | None = None

    def to_dict(self):
        return asdict(self)


EARLY_STOPPING_VARIANTS = {
    "fixed_3": EarlyStopRule(),
    "first_pass": EarlyStopRule(stop_on_first_pass=True),
    "marginal": EarlyStopRule(marginal_epsilon=0.01),
    "value_marginal": EarlyStopRule(value_threshold=0.65, marginal_epsilon=0.01),
}

# Frozen acceptance gate (configs/rl/early_stopping_protocol.json).
GATE_MAX_TEST_MEAN_GENERATIONS = 2.7
GATE_MAX_TEST_QUALITY_DROP = 0.01

ENV_OPTIONS = {**GROUP_C_CONFIG, "reward_profile": "quality", "local_first": False}


def should_stop(rule: EarlyStopRule, trajectory: list[dict]) -> bool:
    """Decide stopping from the generation trajectory observed so far.

    Stopping is only allowed when the best-so-far candidate has passed, so a
    wrapper can never stop empty or on a failing best candidate.
    """
    if not trajectory:
        return False
    last = trajectory[-1]
    if not last.get("best_passed"):
        return False
    if rule.stop_on_first_pass:
        return True
    if rule.value_threshold is not None and last["best_j"] is not None \
            and last["best_j"] >= rule.value_threshold:
        return True
    if rule.marginal_epsilon is not None and len(trajectory) >= 2:
        previous = trajectory[-2]
        if previous.get("best_passed") and last["best_j"] is not None \
                and previous["best_j"] is not None \
                and last["best_j"] - previous["best_j"] < rule.marginal_epsilon:
            return True
    return False


def evaluate_policy_with_stopping(
    env: MeshMeshEnv,
    network: QNetwork,
    rule: EarlyStopRule,
    episodes_per_task: int = 10,
) -> dict:
    """Greedy evaluation with an external early-stopping wrapper."""
    records = []
    for task in env.tasks:
        for _ in range(episodes_per_task):
            state, _ = env.reset(options={"task_id": task.task_id})
            done = False
            total_reward = 0.0
            actions = []
            trajectory = []
            tracked_generation = 0
            early_stopped = False
            termination_reason = None
            while not done:
                q_values = network.predict(state)[0]
                action = int(np.argmax(np.where(env.action_mask(), q_values, -np.inf)))
                actions.append(action)
                state, reward, terminated, truncated, info = env.step(action)
                total_reward += reward
                done = terminated or truncated
                if env.generation_count > tracked_generation:
                    tracked_generation = env.generation_count
                    metrics = info.get("metrics") or {}
                    best = env.best_candidate or {}
                    best_j = best.get("_j") if best else None
                    previous_best_j = trajectory[-1]["best_j"] if trajectory else None
                    trajectory.append({
                        "generation": env.generation_count,
                        "action": action,
                        "status": info.get("status"),
                        "candidate_passed": info.get("status") == "passed",
                        "j": float(env._j(metrics)) if metrics else None,
                        "best_j": float(best_j) if best_j is not None else None,
                        "best_passed": best.get("status") == "passed" if best else False,
                        "marginal_best_j": (
                            float(best_j - previous_best_j)
                            if best_j is not None and previous_best_j is not None
                            else None
                        ),
                        "min_shape_quality": metrics.get("min_shape_quality"),
                        "triangles": metrics.get("triangles"),
                        "cache_hit": bool(info.get("cache_hit", False)),
                    })
                if done:
                    termination_reason = info.get("termination_reason")
                elif should_stop(rule, trajectory):
                    early_stopped = True
                    termination_reason = "early_stop"
                    break
            candidate = env.best_candidate or {}
            first_pass_generation = next(
                (entry["generation"] for entry in trajectory if entry["candidate_passed"]),
                None,
            )
            action_counts = {str(action): actions.count(action) for action in sorted(set(actions))}
            records.append({
                "task_id": task.task_id,
                "success": env.passed,
                "return": total_reward,
                "steps": env.generation_count,
                "generations_used": env.generation_count,
                "first_pass_generation": first_pass_generation,
                "early_stopped": early_stopped,
                "stop_reason": termination_reason,
                "candidate_j": candidate.get("_j"),
                "metrics": candidate.get("metrics", env.metrics),
                "cache_hits": env.cache_hits,
                "actual_cost_s": env.actual_cost_s,
                "invalid_actions": env.invalid_actions,
                "actions": actions,
                "action_counts": action_counts,
                "termination_reason": termination_reason,
                "trajectory": trajectory,
            })
    output = {}
    for task in env.tasks:
        subset = [record for record in records if record["task_id"] == task.task_id]
        action_counts = {}
        for record in subset:
            for action, count in record["action_counts"].items():
                action_counts[action] = action_counts.get(action, 0) + count
        generation_distribution = {
            str(generation): sum(record["generations_used"] == generation for record in subset)
            for generation in range(1, BASELINE_GENERATION_BUDGET + 1)
        }
        first_passes = [
            record["first_pass_generation"] for record in subset
            if record["first_pass_generation"] is not None
        ]
        output[task.task_id] = {
            "episodes": len(subset),
            "success_rate": sum(record["success"] for record in subset) / len(subset),
            "mean_return": float(np.mean([record["return"] for record in subset])),
            "mean_steps": float(np.mean([record["steps"] for record in subset])),
            "mean_generations": float(np.mean([record["generations_used"] for record in subset])),
            "generation_distribution": generation_distribution,
            "mean_first_pass_generation": (
                float(np.mean(first_passes)) if first_passes else None
            ),
            "episodes_with_first_pass": len(first_passes),
            "early_stop_rate": float(np.mean([record["early_stopped"] for record in subset])),
            "mean_candidate_j": float(np.mean([
                record["candidate_j"] if record["candidate_j"] is not None else 0.0
                for record in subset
            ])),
            "mean_actual_cost_s": float(np.mean([record["actual_cost_s"] for record in subset])),
            "mean_min_shape_quality": float(np.mean([
                record["metrics"].get("min_shape_quality", 0) for record in subset
            ])),
            "mean_low_quality_fraction": float(np.mean([
                record["metrics"].get("low_shape_quality_fraction", 1) for record in subset
            ])),
            "mean_triangles": float(np.mean([
                record["metrics"].get("triangles", 0) for record in subset
            ])),
            "action_counts": action_counts,
            "termination_reasons": {
                reason: sum(record["termination_reason"] == reason for record in subset)
                for reason in sorted({str(record["termination_reason"]) for record in subset})
            },
        }
    return {"tasks": output, "records": records}


def _stopping_comparison_records(evaluations, tasks):
    """Adapt evaluate_policy_with_stopping outputs to _aggregate_strategy fields."""
    split_by_task = {task.task_id: task.split for task in tasks}
    counts = {}
    records = []
    for evaluation in evaluations:
        for record in evaluation["records"]:
            task_id = record["task_id"]
            counts[task_id] = counts.get(task_id, 0) + 1
            records.append({
                "strategy": "rl",
                "task_id": task_id,
                "split": split_by_task[task_id],
                "repeat": counts[task_id],
                "success": bool(record["success"]),
                "generations": int(record["generations_used"]),
                "cost_s": float(record["actual_cost_s"]),
                "metrics": record.get("metrics", {}),
                "invalid_actions": record.get("invalid_actions", 0),
                "actions": record.get("actions", []),
                "action_counts": record.get("action_counts", {}),
                "first_pass_generation": record.get("first_pass_generation"),
                "early_stopped": bool(record.get("early_stopped", False)),
                "candidate_j": record.get("candidate_j"),
                "termination_reason": record.get("termination_reason"),
            })
    return records


def _extra_aggregates(records):
    first_passes = [
        record["first_pass_generation"] for record in records
        if record.get("first_pass_generation") is not None
    ]
    return {
        "generation_distribution": {
            str(generation): sum(record["generations"] == generation for record in records)
            for generation in range(1, BASELINE_GENERATION_BUDGET + 1)
        },
        "mean_first_pass_generation": float(np.mean(first_passes)) if first_passes else None,
        "episodes_with_first_pass": len(first_passes),
        "early_stop_rate": float(np.mean([record["early_stopped"] for record in records]))
        if records else 0.0,
        "empty_stops": sum(
            1 for record in records
            if record["early_stopped"] and record["generations"] == 0
        ),
    }


def _paired_deltas(records_by_variant, control="fixed_3"):
    """Paired per-(seed, task, repeat) deltas of each variant vs fixed_3."""
    if control not in records_by_variant:
        return {}
    def key(record):
        return (record["seed"], record["task_id"], record["repeat"])
    control_by_key = {key(record): record for record in records_by_variant[control]}
    paired = {}
    for variant, records in records_by_variant.items():
        if variant == control:
            continue
        rows = [record for record in records if key(record) in control_by_key]
        def quality(record):
            return float(record["metrics"].get("min_shape_quality", 0.0))
        def triangles(record):
            return float(record["metrics"].get("triangles", 0.0))
        paired[variant] = {
            "pairs": len(rows),
            "mean_delta_generations": float(np.mean([
                record["generations"] - control_by_key[key(record)]["generations"]
                for record in rows
            ])) if rows else 0.0,
            "mean_delta_min_shape_quality": float(np.mean([
                quality(record) - quality(control_by_key[key(record)]) for record in rows
            ])) if rows else 0.0,
            "mean_delta_triangles": float(np.mean([
                triangles(record) - triangles(control_by_key[key(record)]) for record in rows
            ])) if rows else 0.0,
            "success_flips_control_pass_variant_fail": sum(
                1 for record in rows
                if control_by_key[key(record)]["success"] and not record["success"]
            ),
            "success_flips_control_fail_variant_pass": sum(
                1 for record in rows
                if not control_by_key[key(record)]["success"] and record["success"]
            ),
        }
    return paired


def _gate_results(variant_summary):
    """Frozen test-split gate per early-stopping variant vs fixed_3."""
    if "fixed_3" not in variant_summary:
        return {}
    control_test = variant_summary["fixed_3"]["by_split"].get("test", {})
    results = {}
    for variant, summary in variant_summary.items():
        if variant == "fixed_3":
            continue
        test = summary["by_split"].get("test", {})
        checks = {
            "test_success_rate_not_below_fixed_3": (
                test.get("success_rate", 0.0) >= control_test.get("success_rate", 0.0)
            ),
            "test_mean_generations_at_most_2.7": (
                test.get("mean_generations", float("inf")) <= GATE_MAX_TEST_MEAN_GENERATIONS
            ),
            "test_mean_min_shape_quality_at_least_fixed_3_minus_0.01": (
                test.get("mean_min_shape_quality", 0.0)
                >= control_test.get("mean_min_shape_quality", 0.0) - GATE_MAX_TEST_QUALITY_DROP
            ),
            "test_mean_invalid_actions_zero": test.get("mean_invalid_actions", 1.0) == 0.0,
            "empty_stops_zero": summary.get("empty_stops", 1) == 0,
        }
        results[variant] = {"passed": all(checks.values()), "checks": checks}
    return results


def run_early_stopping_experiment(
    output_dir: Path,
    *,
    seeds: tuple[int, ...] = (1, 7, 42, 123, 2024),
    episodes: int = 1000,
    eval_episodes: int = 30,
    variants: tuple[str, ...] = tuple(EARLY_STOPPING_VARIANTS),
    tasks: tuple[BenchmarkTask, ...] | None = None,
    curriculum_stages: tuple[tuple[float, tuple[BenchmarkTask, ...]], ...] | None = None,
    extended_action_grid: bool = True,
) -> dict:
    if not extended_action_grid:
        raise ValueError("early-stopping experiment requires extended_action_grid=True")
    if not seeds:
        raise ValueError("seeds must not be empty")
    if len(set(seeds)) != len(seeds):
        raise ValueError("seeds must be unique")
    if not variants:
        raise ValueError("variants must not be empty")
    if len(set(variants)) != len(variants):
        raise ValueError("variants must be unique")
    unknown = sorted(set(variants) - set(EARLY_STOPPING_VARIANTS))
    if unknown:
        raise ValueError(f"Unknown early-stopping variants: {unknown}")
    if episodes <= 0:
        raise ValueError("episodes must be positive")
    if eval_episodes <= 0:
        raise ValueError("eval_episodes must be positive")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    tasks = tasks or CURRICULUM_V3_RL_TASKS
    curriculum_stages = curriculum_stages or CURRICULUM_STAGES
    evaluator = CachedSkillEvaluator(output_dir / "cache")
    train_tasks = tuple(task for task in tasks if task.split == "train")
    evaluation_tasks = tuple(task for task in tasks if task.split in {"validation", "test"})
    validation_tasks = tuple(task for task in evaluation_tasks if task.split == "validation")
    test_tasks = tuple(task for task in evaluation_tasks if task.split == "test")

    records_by_variant = {variant: [] for variant in variants}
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
        for variant in variants:
            rule = EARLY_STOPPING_VARIANTS[variant]
            variant_dir = run_dir / variant
            validation_env = MeshMeshEnv(
                validation_tasks,
                variant_dir,
                seed=seed,
                evaluator=evaluator,
                **ENV_OPTIONS,
                extended_action_grid=extended_action_grid,
            )
            validation = evaluate_policy_with_stopping(
                validation_env, network, rule, eval_episodes
            )
            test_env = MeshMeshEnv(
                test_tasks,
                variant_dir,
                seed=seed,
                evaluator=evaluator,
                **ENV_OPTIONS,
                extended_action_grid=extended_action_grid,
            )
            test = evaluate_policy_with_stopping(test_env, network, rule, eval_episodes)
            atomic_write_json(variant_dir / "validation.json", validation)
            atomic_write_json(variant_dir / "test.json", test)
            records = _stopping_comparison_records([validation, test], evaluation_tasks)
            for record in records:
                record.update({"variant": variant, "seed": seed})
            records_by_variant[variant].extend(records)
            seed_variant_summaries[variant] = {
                "validation": validation["tasks"],
                "test": test["tasks"],
            }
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
            "variants": seed_variant_summaries,
        }
        atomic_write_json(run_dir / "summary.json", run_summary)
        run_summaries.append({
            "seed": seed,
            "summary": str(run_dir / "summary.json"),
            "training": training,
            "tail_metrics": tail,
        })

    variant_summary = {}
    for variant in variants:
        summary = _aggregate_strategy(records_by_variant[variant])
        summary.update(_extra_aggregates(records_by_variant[variant]))
        quality_values = [
            _aggregate_strategy([
                record for record in records_by_variant[variant] if record["seed"] == seed
            ])["mean_min_shape_quality"]
            for seed in seeds
        ]
        generation_values = [
            _aggregate_strategy([
                record for record in records_by_variant[variant] if record["seed"] == seed
            ])["mean_generations"]
            for seed in seeds
        ]
        summary.update({
            "seed_quality_values": quality_values,
            "seed_quality_std": float(np.std(quality_values)),
            "seed_generation_values": generation_values,
            "seed_generation_std": float(np.std(generation_values)),
        })
        variant_summary[variant] = summary

    by_seed = {
        str(seed): {
            variant: _aggregate_strategy([
                record for record in records_by_variant[variant] if record["seed"] == seed
            ])
            for variant in variants
        }
        for seed in seeds
    }
    comparison = {
        "scope": "early stopping on the extended action grid",
        "base_config": {**ENV_OPTIONS, "extended_action_grid": extended_action_grid},
        "dqn_variant": "slow_target",
        "generation_budget": BASELINE_GENERATION_BUDGET,
        "extended_action_grid": extended_action_grid,
        "seeds": list(seeds),
        "episodes_per_seed": episodes,
        "repeats_per_task": eval_episodes,
        "tasks": [task.to_dict() for task in evaluation_tasks],
        "stopping_variant_definitions": {
            variant: EARLY_STOPPING_VARIANTS[variant].to_dict() for variant in variants
        },
        "variants": variant_summary,
        "by_seed": by_seed,
        "paired_vs_fixed_3": _paired_deltas(records_by_variant),
        "gate_results": _gate_results(variant_summary),
        "gate_definition": {
            "test_mean_generations_at_most": GATE_MAX_TEST_MEAN_GENERATIONS,
            "test_mean_min_shape_quality_drop_at_most": GATE_MAX_TEST_QUALITY_DROP,
            "protocol": "configs/rl/early_stopping_protocol.json",
        },
        "notes": [
            "One quality_reward policy per seed (extended grid, slow_target, curriculum) is trained once and evaluated under every stopping variant; variants are paired by (seed, task, repeat).",
            "The environment stop action stays masked (terminate_on_pass=false); stopping is an external wrapper decision after each generation and requires a passed best-so-far candidate.",
            "Variants share one real mesh cache evaluated sequentially; cache hits cost 0, so reported wall cost is order-dependent and generations are the primary efficiency metric.",
            "Deterministic greedy evaluation makes repeats within (seed, task) identical; distinct trajectories number seeds x tasks.",
        ],
    }
    acceptance = verify_committed_meshes(evaluator, output_dir / "independent_acceptance.json")
    summary = {
        "scope": "extended-grid mesh RL early-stopping experiment",
        "status": "completed",
        "config": {
            "seeds": list(seeds),
            "episodes_per_seed": episodes,
            "eval_episodes_per_task": eval_episodes,
            "generation_budget": BASELINE_GENERATION_BUDGET,
            "extended_action_grid": extended_action_grid,
            **ENV_OPTIONS,
            "dqn_variant": "slow_target",
            "stopping_variants": list(variants),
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
            "note": "Shared cache-miss candidate time across all seeds.",
        },
        "independent_acceptance": acceptance,
        "limitations": [
            "Covered tasks are the frozen curriculum-v3 evaluation subset (4 validation + unseen v3 test), not every Phase 4 geometry.",
            "Stopping thresholds were frozen from validation trajectories only (configs/rl/early_stopping_protocol.json); the unseen v3 threshold is unchanged.",
            "The policy was trained under a fixed 3-generation horizon with the stop action masked; early stopping is an evaluation-time wrapper, not a learned stopping policy.",
        ],
    }
    atomic_write_json(output_dir / "stopping_variants.json", comparison["stopping_variant_definitions"])
    atomic_write_json(output_dir / "comparison.json", comparison)
    atomic_write_json(output_dir / "summary.json", summary)
    return summary
