"""Minimal MCP server exposing MeshAgent capabilities (optional `mcp` extra).

Tools are a curated facade over the deterministic tool/skill layer:
capability listing plus validated 2D mesh generation in a temp workspace.
"""

import tempfile
from pathlib import Path

from .planar_evaluator import CASES
from .schemas import MeshConstraints, MeshTaskSpec
from .skills.meshing import GenerateValidatedMeshSkill
from .tools import build_default_registry


def generate_validated_mesh(
    case: str,
    global_size_mm: float = 3.5,
    local_size_mm: float = 0.75,
    algorithm: str = "frontal-delaunay",
    refine: str | None = None,
) -> dict:
    """Generate and independently validate a 2D mesh for a parametric case."""
    if case not in CASES:
        return {"status": "failed", "error": f"unknown case {case!r}; expected one of {sorted(CASES)}"}
    try:
        constraints = MeshConstraints(
            global_size_mm=float(global_size_mm),
            local_size_mm=float(local_size_mm),
            algorithm=algorithm,
        )
        task = MeshTaskSpec(
            task_id="mcp-demo", case=case, refine=refine, constraints=constraints
        )
    except Exception as error:
        return {"status": "failed", "error": f"invalid constraints: {error}"}
    workspace = Path(tempfile.mkdtemp(prefix="meshagent-mcp-"))
    result = GenerateValidatedMeshSkill(max_attempts=1).run(task, workspace)
    metrics = result.data.get("metrics") or {}
    return {
        "status": result.status,
        "error": result.error.message if result.error else None,
        "case": case,
        "refine": refine,
        "metrics": {
            key: metrics.get(key)
            for key in ("triangles", "min_shape_quality", "shape_quality_p05",
                        "low_shape_quality_fraction", "nodes")
        },
        "workspace": str(workspace),
    }


def list_capabilities() -> dict:
    """List underlying deterministic tools available through this server."""
    registry = build_default_registry()
    tools = []
    for name in sorted(registry._tools):
        tool = registry._tools[name]
        tools.append({"name": name, "description": getattr(tool, "description", "")})
    return {"tools": tools, "cases": sorted(CASES)}


def build_server():
    from mcp.server.mcpserver import MCPServer

    server = MCPServer("meshagent")
    server.tool()(generate_validated_mesh)
    server.tool()(list_capabilities)
    return server


def main():
    build_server().run()


if __name__ == "__main__":
    main()
