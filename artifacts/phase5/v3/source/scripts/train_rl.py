"""Train and evaluate the Phase 5 discrete DQN mesh policy."""

import argparse
import json
from pathlib import Path
import sys

from mesh_agent.benchmarks import BenchmarkCatalog
from mesh_agent.rl.experiment import ExperimentConfig, run_experiment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new experiment directory")
    parser.add_argument("--seeds", nargs="+", type=int, default=[1, 7, 42])
    parser.add_argument("--episodes", type=int, default=300)
    parser.add_argument("--eval-episodes", type=int, default=10)
    parser.add_argument("--ablation-episodes", type=int, default=150)
    parser.add_argument("--skip-ablations", action="store_true")
    parser.add_argument("--baseline-summary", type=Path,
                        default=Path("artifacts/phase4/v1/benchmark/summary.json"))
    args = parser.parse_args()
    try:
        if args.output.exists():
            raise ValueError(f"Output already exists: {args.output}")
        config = ExperimentConfig(tuple(args.seeds), args.episodes, args.eval_episodes,
                                  args.ablation_episodes, not args.skip_ablations)
        summary = run_experiment(BenchmarkCatalog(), args.output, args.baseline_summary, config)
        print(f"Summary: {args.output / 'summary.json'}")
        print(json.dumps({"selected_seed": summary["selected_seed_by_validation"],
                          "rl_test": summary["rl_test"],
                          "baseline_test": summary["phase4_baseline_test"],
                          "real_llm_only": summary["real_llm_only"]}, indent=2, ensure_ascii=False))
        return 0
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
