"""Backward-compatible entry point for Phase 1 acceptance archiving."""

from mesh_agent.archive import main


if __name__ == "__main__":
    raise SystemExit(main())
