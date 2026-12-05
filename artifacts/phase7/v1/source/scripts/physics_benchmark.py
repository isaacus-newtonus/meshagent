"""Run the Phase 6 Poisson mesh benchmark."""

import argparse
import json
from pathlib import Path
import sys

from mesh_agent.physics.experiment import run_suite


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new benchmark directory")
    parser.add_argument("--cases", nargs="+", choices=("rectangle", "l-shape"), default=["rectangle", "l-shape"])
    args = parser.parse_args()
    try:
        if args.output.exists():
            raise ValueError(f"Output already exists: {args.output}")
        summary = run_suite(args.output, tuple(args.cases))
        print(f"Summary: {args.output / 'summary.json'}")
        print(json.dumps({"status": summary["status"], "cases": list(summary["cases"]),
                          "linear_elasticity": summary["linear_elasticity"],
                          "cfd": summary["cfd"]}, indent=2))
        return 0
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
