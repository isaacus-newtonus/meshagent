import json
from pathlib import Path
import tempfile
import unittest

from mesh_agent.runtime import CandidateStore, TaskState, TaskStateMachine, TrajectoryStore, replay_trajectory
from mesh_agent.tools import build_default_registry
from mesh_agent.tools.base import ToolContext


class Phase2RuntimeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-runtime-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_state_machine_rejects_invalid_transition(self):
        state = TaskStateMachine("task")
        with self.assertRaises(ValueError):
            state.transition(TaskState.COMMITTED)
        state.transition(TaskState.GEOMETRY_ANALYZED)
        state.transition(TaskState.CONFIGURED)
        self.assertEqual(state.state, TaskState.CONFIGURED)

    def test_candidate_commit_rollback_and_validation_gate(self):
        store = CandidateStore(self.root)
        first = self.root / "first.msh"
        second = self.root / "second.msh"
        first.write_bytes(b"first")
        second.write_bytes(b"second")
        rejected = store.create(first, {"status": "failed", "failures": ["bad"]})
        with self.assertRaises(ValueError):
            store.commit(rejected.candidate_id)
        one = store.create(first, {"status": "passed", "metrics": {}})
        two = store.create(second, {"status": "passed", "metrics": {}})
        store.commit(one.candidate_id)
        self.assertEqual(store.current().candidate_id, one.candidate_id)
        self.assertEqual((self.root / "mesh.msh").read_bytes(), b"first")
        store.commit(two.candidate_id)
        self.assertEqual((self.root / "mesh.msh").read_bytes(), b"second")
        store.rollback()
        self.assertEqual(store.current().candidate_id, one.candidate_id)
        self.assertEqual((self.root / "mesh.msh").read_bytes(), b"first")

    def test_trajectory_replay_matches_result_hashes(self):
        registry = build_default_registry()
        trajectory = TrajectoryStore(self.root / "trajectory.jsonl")
        context = ToolContext(self.root, trajectory.record)
        first = registry.invoke("analyze_geometry", {"case": "rectangle"}, context)
        second = registry.invoke("set_global_size", {
            "constraints": first.data["geometry"] | {}, "global_size_mm": 3.0,
        }, context)
        self.assertEqual(first.status, "passed")
        self.assertEqual(second.status, "failed")
        replay_root = self.root / "replay"
        replay_root.mkdir()
        result = replay_trajectory(self.root / "trajectory.jsonl", registry, replay_root,
                                   replay_log=replay_root / "replay.jsonl")
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["event_count"], 2)
        events = TrajectoryStore(replay_root / "replay.jsonl").read()
        self.assertEqual(len(events), 2)
        self.assertTrue(all("result_sha256" in event for event in events))


if __name__ == "__main__":
    unittest.main()
