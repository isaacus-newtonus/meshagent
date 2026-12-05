"""Backward-compatible entry point for the planar mesh generator."""

from mesh_agent.planar_mesher import main


if __name__ == "__main__":
    raise SystemExit(main())
