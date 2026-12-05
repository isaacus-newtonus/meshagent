"""Transport-independent atomic tool contract and registry."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import time
from typing import Any, Callable

from ..errors import ErrorInfo, MeshAgentError, ToolExecutionError, ValidationError
from ..schemas import ToolResult


@dataclass(frozen=True)
class ToolContext:
    workspace: Path
    recorder: Callable[[dict[str, Any]], None] | None = None


class Tool(ABC):
    name: str
    version: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    side_effects: tuple[str, ...] = ()

    def validate_input(self, inputs: dict[str, Any]):
        if not isinstance(inputs, dict):
            raise ValidationError(f"{self.name} inputs must be an object")

    @abstractmethod
    def run(self, inputs: dict[str, Any], context: ToolContext) -> ToolResult:
        raise NotImplementedError

    def descriptor(self):
        return {"name": self.name, "version": self.version, "description": self.description,
                "input_schema": self.input_schema, "output_schema": self.output_schema,
                "side_effects": list(self.side_effects)}


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool):
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = tool
        return tool

    def get(self, name: str) -> Tool:
        try:
            return self._tools[name]
        except KeyError as error:
            raise ValidationError(f"Unknown tool: {name}") from error

    def list_tools(self):
        return [self._tools[name].descriptor() for name in sorted(self._tools)]

    def invoke(self, name: str, inputs: dict[str, Any], context: ToolContext) -> ToolResult:
        tool = self.get(name)
        started = time.perf_counter()
        try:
            tool.validate_input(inputs)
            result = tool.run(inputs, context)
            if not isinstance(result, ToolResult):
                raise ToolExecutionError(f"Tool {name} returned an invalid result")
        except MeshAgentError as error:
            result = ToolResult.failure(error.error)
        except Exception as error:
            result = ToolResult.failure(ErrorInfo("internal_error", f"{type(error).__name__}: {error}"))
        elapsed = time.perf_counter() - started
        event = {
            "tool": tool.name,
            "tool_version": tool.version,
            "inputs": inputs,
            "status": result.status,
            "elapsed_s": round(elapsed, 6),
            "result_sha256": result_hash(result),
            "error": result.error.to_dict() if result.error else None,
            "artifacts": result.artifacts or {},
        }
        if context.recorder is not None:
            context.recorder(event)
        return result


def result_hash(result: ToolResult) -> str:
    payload = json.dumps(result.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return sha256(payload.encode("utf-8")).hexdigest()


def file_hash(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def workspace_path(context: ToolContext, value: str, *, label: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{label} must be a nonempty relative path")
    root = context.workspace.resolve()
    path = (root / value).resolve()
    if path == root or root not in path.parents:
        raise ValidationError(f"{label} must stay inside the workspace")
    return path
