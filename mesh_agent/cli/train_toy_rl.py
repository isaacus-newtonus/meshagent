"""Train and evaluate the deterministic toy mesh policy."""

import argparse
import json
from pathlib import Path
import sys

from mesh_agent.rl.toy_experiment import run_toy_experiment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new experiment directory")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--episodes", type=int, default=200)
    parser.add_argument("--eval-episodes", type=int, default=20)
    args = parser.parse_args()
    try:
        summary = run_toy_experiment(
            args.output,
            seed=args.seed,
            episodes=args.episodes,
            eval_episodes=args.eval_episodes,
        )
        print(f"Summary: {args.output / 'summary.json'}")
        print(json.dumps({
            "scope": summary["scope"],
            "validation": summary["validation"]["tasks"],
            "test": summary["test"]["tasks"],
            "evaluator": summary["evaluator"],
        }, indent=2, ensure_ascii=False))
        return 0
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
