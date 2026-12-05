"""Atomic tool registry and default Phase 2 tool set."""

from .base import ToolRegistry
from .configuration import SetGlobalSizeTool, SetLocalSizeTool, SetMeshAlgorithmTool
from .geometry import AnalyzeGeometryTool, DetectFeaturesTool
from .meshing import EvaluateMeshTool, ExportMeshTool, GenerateMeshTool, LocateBadElementsTool


def build_default_registry() -> ToolRegistry:
    registry = ToolRegistry()
    for tool in (
        AnalyzeGeometryTool(),
        DetectFeaturesTool(),
        SetGlobalSizeTool(),
        SetLocalSizeTool(),
        SetMeshAlgorithmTool(),
        GenerateMeshTool(),
        EvaluateMeshTool(),
        LocateBadElementsTool(),
        ExportMeshTool(),
    ):
        registry.register(tool)
    return registry
