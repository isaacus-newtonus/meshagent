from pathlib import Path
import tempfile
import unittest

from mesh_agent.agent.controller import AgentBudget, MeshAgent
from mesh_agent.agent.models import ScriptedModel
from mesh_agent.agent.planner import Planner
from mesh_agent.agent.task_parser import parse_natural_language
from mesh_agent.errors import TaskClarificationError, ValidationError


class Phase3AgentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-agent-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_natural_language_maps_constraints_and_assumptions(self):
        task = parse_natural_language(
            "对带孔平板生成二维三角形网格，在孔缘局部加密，保持边界标签，单元数不超过 20000，最小质量至少 0.15",
            "nl-task",
        )
        self.assertEqual(task.case, "single-hole")
        self.assertIsNone(task.refine)
        self.assertEqual(task.constraints.max_triangles, 20000)
        self.assertEqual(task.constraints.min_shape_quality, 0.15)
        self.assertIn("boundary_labels", task.hard_constraints)
        self.assertTrue(task.assumptions)

    def test_ambiguous_task_requires_clarification(self):
        for text in ("生成一个网格", "对双孔板生成网格", "矩形全局尺寸 3.5"):
            with self.subTest(text=text), self.assertRaises(TaskClarificationError):
                parse_natural_language(text)
        with self.assertRaises(ValidationError):
            parse_natural_language("矩形左孔加密")

    def test_agent_commits_valid_mesh_with_rule_based_policy(self):
        task = parse_natural_language("生成单孔板网格，单元数不超过 2000，最小质量至少 0.15", "success")
        result = MeshAgent(budget=AgentBudget(max_generations=2)).run(task, self.root / "success")
        self.assertEqual(result.status, "passed", result.to_dict())
        self.assertTrue((self.root / "success/mesh.msh").is_file())
        self.assertTrue((self.root / "success/trajectory.jsonl").is_file())
        self.assertTrue((self.root / "success/agent_trace.jsonl").is_file())

    def test_agent_recovers_from_triangle_budget_failure(self):
        task = parse_natural_language("生成单孔板网格，单元数不超过 300，最小质量至少 0.15", "recovery")
        model = ScriptedModel([
            {"strategy": "balanced", "rationale": "Start from validated defaults."},
            {"action": "increase_size", "rationale": "Reduce triangle count to satisfy the hard cap."},
        ])
        result = MeshAgent(model=model, budget=AgentBudget(max_generations=3)).run(task, self.root / "recovery")
        self.assertEqual(result.status, "passed", result.to_dict())
        self.assertEqual(len(result.attempts), 2)
        self.assertEqual(result.attempts[0]["evaluation"]["status"], "failed")
        self.assertEqual(result.attempts[1]["evaluation"]["status"], "passed")

    def test_budget_exhaustion_retains_best_candidate_without_commit(self):
        task = parse_natural_language("生成矩形网格，单元数不超过 1", "budget")
        result = MeshAgent(budget=AgentBudget(max_generations=1)).run(task, self.root / "budget")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error.code, "budget_exhausted")
        self.assertIn("best_candidate_id", result.data)
        self.assertFalse((self.root / "budget/mesh.msh").exists())

    def test_illegal_model_output_never_reaches_tools(self):
        task = parse_natural_language("生成矩形网格", "illegal")
        model = ScriptedModel([{"strategy": "invent", "rationale": "bad"}])
        result = MeshAgent(model=model).run(task, self.root / "illegal")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error.code, "model_output_error")
        self.assertFalse((self.root / "illegal/trajectory.jsonl").exists())

    def test_planner_rejects_unknown_fields(self):
        task = parse_natural_language("生成矩形网格", "planner")
        model = ScriptedModel([{"strategy": "balanced", "rationale": "ok", "tool_calls": []}])
        with self.assertRaises(Exception) as caught:
            Planner().plan(task, model)
        self.assertEqual(getattr(caught.exception, "error", None).code, "model_output_error")


if __name__ == "__main__":
    unittest.main()
