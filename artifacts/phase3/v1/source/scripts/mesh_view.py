"""Backward-compatible entry point for offline mesh preview generation."""

from mesh_agent.viewer import main


if __name__ == "__main__":
    raise SystemExit(main())
