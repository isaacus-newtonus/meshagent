"""Compatibility wrapper for the Phase 3 agent CLI."""

from mesh_agent.cli.agent import main


if __name__ == "__main__":
    raise SystemExit(main())
