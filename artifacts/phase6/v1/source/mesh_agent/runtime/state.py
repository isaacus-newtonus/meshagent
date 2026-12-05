"""Explicit task state machine for deterministic and agent-driven workflows."""

from dataclasses import dataclass, field
from enum import Enum
import time


class TaskState(str, Enum):
    CREATED = "created"
    GEOMETRY_ANALYZED = "geometry_analyzed"
    CONFIGURED = "configured"
    CANDIDATE_GENERATED = "candidate_generated"
    EVALUATED = "evaluated"
    COMMITTED = "committed"
    ROLLED_BACK = "rolled_back"
    FAILED = "failed"


ALLOWED_TRANSITIONS = {
    TaskState.CREATED: {TaskState.GEOMETRY_ANALYZED, TaskState.FAILED},
    TaskState.GEOMETRY_ANALYZED: {TaskState.CONFIGURED, TaskState.FAILED},
    TaskState.CONFIGURED: {TaskState.CANDIDATE_GENERATED, TaskState.FAILED},
    TaskState.CANDIDATE_GENERATED: {TaskState.EVALUATED, TaskState.FAILED},
    TaskState.EVALUATED: {TaskState.COMMITTED, TaskState.CANDIDATE_GENERATED, TaskState.CONFIGURED, TaskState.FAILED},
    TaskState.COMMITTED: {TaskState.ROLLED_BACK, TaskState.CONFIGURED, TaskState.FAILED},
    TaskState.ROLLED_BACK: {TaskState.COMMITTED, TaskState.CONFIGURED, TaskState.FAILED},
    TaskState.FAILED: {TaskState.CREATED},
}


@dataclass
class TaskStateMachine:
    task_id: str
    state: TaskState = TaskState.CREATED
    history: list[dict] = field(default_factory=list)

    def transition(self, target: TaskState, reason: str = ""):
        if not isinstance(target, TaskState):
            raise ValueError("target must be a TaskState")
        if target not in ALLOWED_TRANSITIONS[self.state]:
            raise ValueError(f"Invalid transition {self.state.value} -> {target.value}")
        event = {"from": self.state.value, "to": target.value, "reason": reason,
                 "timestamp": time.time()}
        self.history.append(event)
        self.state = target
        return event

    def to_dict(self):
        return {"task_id": self.task_id, "state": self.state.value, "history": self.history}
