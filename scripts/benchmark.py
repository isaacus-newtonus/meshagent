"""Compatibility wrapper for the Phase 4 benchmark CLI."""

from mesh_agent.cli.benchmark import main


if __name__ == "__main__":
    raise SystemExit(main())
