"""Run the frozen Phase 4 benchmark and trajectory collection."""

import argparse
import json
from pathlib import Path
import sys

from mesh_agent.benchmarks import BASELINES, BENCHMARK_TASKS, BenchmarkCatalog
from mesh_agent.benchmarks.runner import BenchmarkRunConfig, BenchmarkRunner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new benchmark output directory")
    parser.add_argument("--baselines", nargs="+", choices=sorted(BASELINES), default=list(BASELINES))
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--tasks", nargs="+", choices=[task.task_id for task in BENCHMARK_TASKS])
    args = parser.parse_args()
    try:
        if args.output.exists():
            raise ValueError(f"Output already exists: {args.output}")
        tasks = tuple(task for task in BENCHMARK_TASKS if not args.tasks or task.task_id in args.tasks)
        catalog = BenchmarkCatalog(tasks)
        config = BenchmarkRunConfig(tuple(args.baselines), args.repeats, args.seed)
        summary = BenchmarkRunner(catalog, config).run(args.output)
        print(f"Summary: {args.output / 'summary.json'}")
        print(f"Dataset: {args.output / 'datasets/trajectories.jsonl'}")
        print(json.dumps({"status": summary["status"],
                          "sampled_replay": summary["sampled_replay"]["status"],
                          "real_llm_only": summary["real_llm_only"]}, indent=2))
        return 0 if summary["status"] == "passed" else 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
