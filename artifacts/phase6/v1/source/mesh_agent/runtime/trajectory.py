"""Append-only JSONL trajectories and deterministic tool-call replay."""

import json
from pathlib import Path
import time

from ..tools.base import ToolContext, ToolRegistry, result_hash


class TrajectoryStore:
    def __init__(self, path: Path):
        self.path = path

    def record(self, event: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        sequence = len(self.read()) + 1
        payload = {"sequence": sequence, "timestamp": time.time(), **event}
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, sort_keys=True, ensure_ascii=True, allow_nan=False, default=str))
            stream.write("\n")

    def read(self) -> list[dict]:
        if not self.path.is_file():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]


def replay_trajectory(path: Path, registry: ToolRegistry, workspace: Path, *, replay_log: Path | None = None):
    events = TrajectoryStore(path).read()
    context = ToolContext(workspace, TrajectoryStore(replay_log).record if replay_log else None)
    mismatches = []
    for event in events:
        result = registry.invoke(event["tool"], event["inputs"], context)
        actual_hash = result_hash(result)
        if actual_hash != event["result_sha256"]:
            mismatches.append({
                "sequence": event["sequence"],
                "tool": event["tool"],
                "expected_sha256": event["result_sha256"],
                "actual_sha256": actual_hash,
                "expected_status": event["status"],
                "actual_status": result.status,
            })
    return {"status": "passed" if not mismatches else "failed",
            "event_count": len(events), "mismatches": mismatches}
