"""Structured errors shared by schemas, tools, skills, and runtime."""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ErrorInfo:
    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self):
        return {"code": self.code, "message": self.message, "details": self.details}


class MeshAgentError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.error = ErrorInfo(code, message, details or {})

    def to_dict(self):
        return self.error.to_dict()


class ValidationError(MeshAgentError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__("validation_error", message, details)


class ToolExecutionError(MeshAgentError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__("tool_execution_error", message, details)


class GenerationError(MeshAgentError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__("generation_error", message, details)


class EvaluationError(MeshAgentError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__("evaluation_error", message, details)


class BudgetExceededError(MeshAgentError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__("budget_exceeded", message, details)


class TaskClarificationError(MeshAgentError):
    def __init__(self, missing_info: list[str], message: str = "Task requires clarification"):
        super().__init__("task_clarification_required", message, {"missing_info": missing_info})


class ModelOutputError(MeshAgentError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__("model_output_error", message, details)
