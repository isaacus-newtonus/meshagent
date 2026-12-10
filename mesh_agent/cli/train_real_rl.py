"""Run real Gmsh mesh RL experiments with independent acceptance."""

import argparse
import json
from pathlib import Path
import sys

from mesh_agent.rl.ablation import run_reward_state_ablation
from mesh_agent.rl.early_stopping import EARLY_STOPPING_VARIANTS, run_early_stopping_experiment
from mesh_agent.rl.transfer_experiment import run_transfer_experiment
from mesh_agent.rl.local_size_experiment import LOCAL_SIZE_VARIANTS, run_local_size_experiment
from mesh_agent.rl.real_smoke import run_best_candidate_experiment, run_real_smoke_experiment
from mesh_agent.rl.stability import STABILITY_VARIANTS, run_training_stability_experiment
from mesh_agent.rl.task_sets import (
    CONSTRAINED_RL_TASKS,
    CURRICULUM_RL_TASKS,
    CURRICULUM_STAGES,
    CURRICULUM_V3_RL_TASKS,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new experiment directory")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--episodes", type=int, default=20)
    parser.add_argument("--eval-episodes", type=int, default=2)
    parser.add_argument("--best-candidate", action="store_true",
                        help="use a fixed 3-generation horizon and select the best legal candidate")
    parser.add_argument("--reward-state-ablation", action="store_true",
                        help="run the reward x state 2x2 ablation")
    parser.add_argument("--stability", action="store_true",
                        help="run the group-C training stability experiment")
    parser.add_argument("--constrained", action="store_true",
                        help="use the strict constrained task set")
    parser.add_argument("--curriculum", action="store_true",
                        help="use staged narrow-gap curriculum with an unseen test geometry")
    parser.add_argument("--curriculum-v3", action="store_true",
                        help="use the curriculum task set with unseen narrow-gap v3")
    parser.add_argument("--local-size-ablation", action="store_true",
                        help="run the narrow-gap local-size strategy ablation")
    parser.add_argument("--extended-grid", action="store_true",
                        help="use the optional extended global/local action grid")
    parser.add_argument("--early-stopping", action="store_true",
                        help="compare fixed 3 generations against candidate-value/marginal-improvement early stopping on the extended grid")
    parser.add_argument("--stopping-variants", nargs="+", choices=sorted(EARLY_STOPPING_VARIANTS),
                        default=list(EARLY_STOPPING_VARIANTS), help="early-stopping variants to run")
    parser.add_argument("--transfer-test", action="store_true",
                        help="decisive new-geometry-family (triple-hole) transfer test on the extended grid")
    parser.add_argument("--seeds", nargs="+", type=int, default=[1, 7, 42],
                        help="seeds used by multi-seed experiments")
    parser.add_argument("--variants", nargs="+", choices=sorted(STABILITY_VARIANTS),
                        default=list(STABILITY_VARIANTS), help="stability variants to run")
    parser.add_argument("--local-variants", nargs="+", choices=sorted(LOCAL_SIZE_VARIANTS),
                        default=list(LOCAL_SIZE_VARIANTS), help="local-size variants to run")
    args = parser.parse_args()
    if args.curriculum_v3 or args.early_stopping:
        tasks = CURRICULUM_V3_RL_TASKS
        curriculum_stages = CURRICULUM_STAGES
    elif args.curriculum:
        tasks = CURRICULUM_RL_TASKS
        curriculum_stages = CURRICULUM_STAGES
    else:
        tasks = CONSTRAINED_RL_TASKS if args.constrained else None
        curriculum_stages = None
    try:
        if args.curriculum and not args.stability and not args.early_stopping:
            raise ValueError("--curriculum requires --stability")
        if args.early_stopping and not args.extended_grid:
            raise ValueError("--early-stopping requires --extended-grid")
        if args.early_stopping and args.curriculum and not args.curriculum_v3:
            raise ValueError("--early-stopping uses the curriculum-v3 task set; pass --curriculum-v3")
        if args.transfer_test and not args.extended_grid:
            raise ValueError("--transfer-test requires --extended-grid")
        if args.transfer_test:
            summary = run_transfer_experiment(
                args.output,
                seeds=tuple(args.seeds),
                episodes=args.episodes,
                eval_episodes=args.eval_episodes,
                extended_action_grid=args.extended_grid,
            )
            metric_keys = (
                "runs",
                "success_rate",
                "mean_min_shape_quality",
                "mean_triangles",
                "mean_generations",
                "mean_invalid_actions",
            )
            print(f"Summary: {args.output / 'summary.json'}")
            print(json.dumps({
                "scope": summary["scope"],
                "config": summary["config"],
                "strategies": {
                    name: {key: data[key] for key in metric_keys if key in data}
                    for name, data in summary["comparison"]["strategies"].items()
                },
                "paired_rl_vs_fixed_3": summary["comparison"]["paired_rl_vs_fixed_3"],
                "gate": summary["comparison"]["gate"],
                "cache": summary["cache"],
                "independent_acceptance": {
                    key: value for key, value in summary["independent_acceptance"].items()
                    if key != "records"
                },
            }, indent=2, ensure_ascii=False))
            return 0
        if args.early_stopping:
            summary = run_early_stopping_experiment(
                args.output,
                seeds=tuple(args.seeds),
                episodes=args.episodes,
                eval_episodes=args.eval_episodes,
                variants=tuple(args.stopping_variants),
                extended_action_grid=args.extended_grid,
                tasks=tasks,
                curriculum_stages=curriculum_stages,
            )
            metric_keys = (
                "runs",
                "success_rate",
                "mean_min_shape_quality",
                "seed_quality_std",
                "mean_triangles",
                "mean_generations",
                "generation_distribution",
                "mean_first_pass_generation",
                "early_stop_rate",
                "empty_stops",
                "mean_invalid_actions",
                "action_counts",
            )
            print(f"Summary: {args.output / 'summary.json'}")
            print(json.dumps({
                "scope": summary["scope"],
                "config": summary["config"],
                "variants": {
                    name: {key: data[key] for key in metric_keys}
                    for name, data in summary["comparison"]["variants"].items()
                },
                "paired_vs_fixed_3": summary["comparison"]["paired_vs_fixed_3"],
                "gate_results": summary["comparison"]["gate_results"],
                "cache": summary["cache"],
                "independent_acceptance": {
                    key: value for key, value in summary["independent_acceptance"].items()
                    if key != "records"
                },
            }, indent=2, ensure_ascii=False))
            return 0
        if args.local_size_ablation:
            summary = run_local_size_experiment(
                args.output,
                seeds=tuple(args.seeds),
                episodes=args.episodes,
                eval_episodes=args.eval_episodes,
                variants=tuple(args.local_variants),
                extended_action_grid=args.extended_grid,
                tasks=tasks,
                curriculum_stages=curriculum_stages,
            )
            metric_keys = (
                "runs",
                "success_rate",
                "mean_min_shape_quality",
                "seed_quality_std",
                "seed_quality_min",
                "seed_quality_max",
                "mean_triangles",
                "mean_generations",
                "mean_invalid_actions",
                "action_counts",
                "tail_return_mean",
                "tail_return_seed_std",
                "tail_success_rate",
            )
            print(f"Summary: {args.output / 'summary.json'}")
            print(json.dumps({
                "scope": summary["scope"],
                "config": summary["config"],
                "variants": {
                    name: {key: data[key] for key in metric_keys}
                    for name, data in summary["comparison"]["variants"].items()
                },
                "paired_vs_control": summary["comparison"]["paired_vs_control"],
                "cache": summary["cache"],
                "independent_acceptance": {
                    key: value for key, value in summary["independent_acceptance"].items()
                    if key != "records"
                },
            }, indent=2, ensure_ascii=False))
            return 0
        if args.stability:
            summary = run_training_stability_experiment(
                args.output,
                seeds=tuple(args.seeds),
                episodes=args.episodes,
                eval_episodes=args.eval_episodes,
                tasks=tasks,
                curriculum_stages=curriculum_stages,
                variants=tuple(args.variants),
            )
            metric_keys = (
                "runs",
                "success_rate",
                "mean_min_shape_quality",
                "seed_quality_std",
                "seed_quality_min",
                "seed_quality_max",
                "mean_triangles",
                "mean_generations",
                "mean_invalid_actions",
                "tail_return_mean",
                "tail_return_seed_std",
                "tail_success_rate",
            )
            print(f"Summary: {args.output / 'summary.json'}")
            print(json.dumps({
                "scope": summary["scope"],
                "config": summary["config"],
                "variants": {
                    name: {key: data[key] for key in metric_keys}
                    for name, data in summary["comparison"]["variants"].items()
                },
                "paired_vs_standard": summary["comparison"]["paired_vs_standard"],
                "cache": summary["cache"],
                "independent_acceptance": {
                    key: value for key, value in summary["independent_acceptance"].items()
                    if key != "records"
                },
            }, indent=2, ensure_ascii=False))
            return 0
        if args.reward_state_ablation:
            summary = run_reward_state_ablation(
                args.output,
                seeds=tuple(args.seeds),
                episodes=args.episodes,
                eval_episodes=args.eval_episodes,
                tasks=tasks,
            )
            metric_keys = (
                "runs",
                "success_rate",
                "mean_min_shape_quality",
                "seed_quality_std",
                "mean_triangles",
                "mean_generations",
                "mean_invalid_actions",
            )
            print(f"Summary: {args.output / 'summary.json'}")
            print(json.dumps({
                "scope": summary["scope"],
                "config": summary["config"],
                "groups": {
                    name: {key: data[key] for key in metric_keys}
                    for name, data in summary["comparison"]["groups"].items()
                },
                "baselines": {
                    name: {key: data[key] for key in metric_keys if key in data}
                    for name, data in summary["comparison"]["baselines"].items()
                },
                "paired_vs_A": summary["comparison"]["paired_vs_A"],
                "cache": summary["cache"],
                "independent_acceptance": {
                    key: value for key, value in summary["independent_acceptance"].items()
                    if key != "records"
                },
            }, indent=2, ensure_ascii=False))
            return 0
        if args.best_candidate:
            summary = run_best_candidate_experiment(
                args.output,
                seeds=tuple(args.seeds),
                episodes=args.episodes,
                eval_episodes=args.eval_episodes,
                tasks=tasks,
            )
            print(f"Summary: {args.output / 'summary.json'}")
            print(json.dumps({
                "scope": summary["scope"],
                "config": summary["config"],
                "comparison": summary["comparison"],
                "independent_acceptance": summary["independent_acceptance"],
            }, indent=2, ensure_ascii=False))
            return 0
        summary = run_real_smoke_experiment(
            args.output,
            seed=args.seed,
            episodes=args.episodes,
            eval_episodes=args.eval_episodes,
            tasks=tasks,
        )
        print(f"Summary: {args.output / 'summary.json'}")
        print(json.dumps({
            "scope": summary["scope"],
            "validation": summary["validation"]["tasks"],
            "test": summary["test"]["tasks"],
            "evaluator": summary["evaluator"],
            "comparison": summary["comparison"],
            "independent_acceptance": {
                key: value for key, value in summary["independent_acceptance"].items()
                if key != "records"
            },
        }, indent=2, ensure_ascii=False))
        return 0
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
