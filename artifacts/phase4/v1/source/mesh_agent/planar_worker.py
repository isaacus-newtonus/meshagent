"""Run Gmsh generation in a process that the caller can stop safely."""

import json
from pathlib import Path
import sys

from .planar_mesher import export_candidate


def main():
    path, job = sys.argv[1:]
    try:
        export_candidate(path=Path(path), **json.loads(job))
    except Exception as error:  # Gmsh reports native failures as plain Exception.
        print(f"Generation failed: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
