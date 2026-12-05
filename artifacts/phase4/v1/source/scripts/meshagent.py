"""Backward-compatible entry point for the STEP mesh CLI."""

from mesh_agent.step_mesher import main


if __name__ == "__main__":
    raise SystemExit(main())
