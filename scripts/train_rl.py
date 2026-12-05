"""Compatibility wrapper for the Phase 5 training CLI."""

from mesh_agent.cli.train_rl import main


if __name__ == "__main__":
    raise SystemExit(main())
