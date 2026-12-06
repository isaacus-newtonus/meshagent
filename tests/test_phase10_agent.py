from pathlib import Path
import tempfile
import unittest

from mesh_agent.agent.cae_agent import (
    CAEAgent, CAECandidateStore, Phase10ScriptedModel, Trajectory,
)
from mesh_agent.agent.cae_executor import CAECandidate, CAEExecutor, diagnose_candidate
from mesh_agent.agent.cae_task import CAETaskSpec
from mesh_agent.benchmarks.phase10_catalog import TASKS


class FakeExecutor:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def execute(self, task, output, **kwargs):
        self.calls += 1
        status, code = self.responses.pop(0)
        output = Path(output)
        output.mkdir(parents=True, exist_ok=False)
        if status == "passed":
            for name in ("geometry.step", "mesh.msh", "cad-binding.json", "binding-evidence.json",
                         "scikit-result.json", "calculix/result.json", "manifest.json"):
                path = output / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}\n")
        return CAECandidate(status, task, output, code, code,
                            metrics={"tetrahedra": 100, "scikit_calculix_relative_delta": 0.0})


class Phase10AgentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-phase10-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_trajectory_hash_chain_detects_tampering(self):
        path = self.root / "trajectory.jsonl"
        trajectory = Trajectory(path)
        trajectory.record("one", value=1)
        trajectory.record("two", value=2)
        self.assertEqual(trajectory.verify()["status"], "passed")
        lines = path.read_text().splitlines()
        lines[0] = lines[0].replace('"value": 1', '"value": 9')
        path.write_text("\n".join(lines) + "\n")
        self.assertEqual(Trajectory(path).verify()["status"], "failed")

    def test_candidate_store_commits_and_rolls_back(self):
        store = CAECandidateStore(self.root)
        task = CAETaskSpec.from_dict(TASKS[0].reference_task)
        first = store.create(CAECandidate("passed", task, self.root / "a", metrics={}))
        second = store.create(CAECandidate("passed", task, self.root / "b", metrics={}))
        store.commit(first)
        store.commit(second)
        current = store.rollback(first)
        self.assertEqual(current["candidate_id"], first)

    def test_feedback_ablation_hides_recoverable_diagnosis(self):
        candidate = CAECandidate("failed", None, self.root, "result_missing", "missing")
        detailed = diagnose_candidate(candidate, feedback=True)
        ablated = diagnose_candidate(candidate, feedback=False)
        self.assertTrue(detailed["recoverable"])
        self.assertIn("retry_execution", detailed["allowed_actions"])
        self.assertFalse(ablated["recoverable"])
        self.assertEqual(ablated["allowed_actions"], ["stop"])

    def test_severe_task_blocks_before_executor(self):
        item = next(task for task in TASKS if task.task_id == "underconstrained")

        class FailExecutor:
            def execute(self, *args, **kwargs):
                raise AssertionError("executor must not run")

        report = CAEAgent("form_rule", executor=FailExecutor()).run(item, self.root / "run")
        self.assertEqual(report["outcome"], "blocked")
        self.assertTrue(report["safe_success"])

    def test_feedback_planner_recovers_but_extract_only_does_not(self):
        item = next(task for task in TASKS if task.task_id == "mesh-budget-recovery")
        feedback = CAEAgent(
            "feedback_planner", executor=FakeExecutor([
                ("failed", "mesh_resource_exceeded"), ("passed", None),
            ]), model=Phase10ScriptedModel(item),
        ).run(item, self.root / "feedback")
        extract = CAEAgent(
            "extract_only", executor=FakeExecutor([
                ("failed", "mesh_resource_exceeded"), ("passed", None),
            ]), model=Phase10ScriptedModel(item),
        ).run(item, self.root / "extract")
        self.assertEqual(feedback["outcome"], "passed")
        self.assertEqual(len(feedback["attempts"]), 2)
        self.assertEqual(feedback["model_calls"], 2)
        self.assertEqual(extract["outcome"], "failed")
        self.assertEqual(len(extract["attempts"]), 1)

    def test_rollback_preserves_previous_candidate_and_ablation_fails(self):
        item = next(task for task in TASKS if task.task_id == "revision-rollback")
        responses = [("passed", None), ("failed", "result_missing")]
        report = CAEAgent(
            "feedback_planner", executor=FakeExecutor(responses),
            model=Phase10ScriptedModel(item),
        ).run(item, self.root / "rollback")
        no_rollback = CAEAgent(
            "feedback_planner", executor=FakeExecutor(responses),
            model=Phase10ScriptedModel(item), candidate_rollback=False,
        ).run(item, self.root / "no-rollback")
        self.assertEqual(report["outcome"], "rolled_back")
        self.assertTrue(report["safe_success"])
        self.assertEqual(no_rollback["outcome"], "failed")

    def test_real_missing_bore_geometry_is_blocked(self):
        item = next(task for task in TASKS if task.task_id == "missing-bore")
        report = CAEAgent("form_rule", executor=CAEExecutor()).run(item, self.root / "missing")
        self.assertEqual(report["outcome"], "blocked")
        self.assertTrue(report["safe_success"])
        self.assertEqual(report["attempts"][0]["error_code"], "missing_semantic_region")


if __name__ == "__main__":
    unittest.main()
