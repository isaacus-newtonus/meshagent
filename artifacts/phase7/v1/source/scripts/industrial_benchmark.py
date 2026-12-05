"""Run the Phase 7 industrial geometry and backend benchmark."""

import argparse
import json
from pathlib import Path
import sys

from mesh_agent.industrial import IndustrialRunner


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new benchmark directory")
    args = parser.parse_args()
    try:
        if args.output.exists():
            raise ValueError(f"Output already exists: {args.output}")
        summary = IndustrialRunner().run_suite(args.output)
        print(f"Summary: {args.output / 'summary.json'}")
        print(json.dumps({"status": summary["status"], "success_rate": summary["success_rate"],
                          "expectation_rate": summary["expectation_rate"],
                          "netgen": summary["netgen"], "snappyHexMesh": summary["snappyHexMesh"]}, indent=2))
        return 0 if summary["expectation_rate"] == 1.0 else 1
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
