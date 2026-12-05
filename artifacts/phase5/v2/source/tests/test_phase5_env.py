from pathlib import Path
import tempfile
import unittest

import numpy as np

from mesh_agent.benchmarks import BenchmarkCatalog
from mesh_agent.rl import CachedSkillEvaluator, MeshMeshEnv


class FakeEvaluator:
    def __init__(self, status="failed", metrics=None, failures=None):
        self.status = status
        self.metrics = metrics or {
            "min_shape_quality": 0.45,
            "shape_quality_p05": 0.55,
            "low_shape_quality_fraction": 0.0,
            "triangles": 180,
            "analytic_area_error_mm2": 0.0,
        }
        self.failures = failures or ["Triangle count 180 exceeds 150"]
        self.calls = 0

    def evaluate(self, task, constraints):
        self.calls += 1
        return {"status": self.status, "metrics": self.metrics, "failures": self.failures,
                "cache_hit": False, "actual_cost_s": 0.01}


class Phase5EnvironmentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-rl-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.task = next(task for task in BenchmarkCatalog().tasks if task.task_id == "rectangle-tight")

    def test_gymnasium_contract_and_successful_termination(self):
        evaluator = FakeEvaluator(status="passed", failures=[])
        env = MeshMeshEnv((self.task,), self.root, evaluator=evaluator)
        observation, info = env.reset(options={"task_id": self.task.task_id})
        self.assertEqual(observation.shape, (26,))
        self.assertEqual(observation.dtype, np.float32)
        observation, reward, terminated, truncated, info = env.step(0)
        self.assertTrue(terminated)
        self.assertFalse(truncated)
        self.assertEqual(info["termination_reason"], "passed")
        self.assertGreater(reward, 1.0)
        self.assertEqual(evaluator.calls, 1)

    def test_invalid_actions_do_not_consume_generation_budget(self):
        env = MeshMeshEnv((self.task,), self.root, evaluator=FakeEvaluator())
        env.reset(options={"task_id": self.task.task_id})
        env.global_index = 0
        _, reward, terminated, _, info = env.step(1)
        self.assertFalse(terminated)
        self.assertEqual(env.remaining, 3)
        self.assertEqual(reward, -0.05)
        env.step(1)
        _, _, terminated, _, info = env.step(1)
        self.assertTrue(terminated)
        self.assertEqual(info["termination_reason"], "invalid_action")
        self.assertEqual(env.generation_count, 0)

    def test_budget_exhaustion_retains_best_legal_candidate(self):
        env = MeshMeshEnv((self.task,), self.root, evaluator=FakeEvaluator())
        env.reset(options={"task_id": self.task.task_id})
        for _ in range(3):
            _, _, terminated, _, info = env.step(4)
        self.assertTrue(terminated)
        self.assertEqual(info["termination_reason"], "budget_exhausted")
        self.assertIsNotNone(env.best_candidate)
        self.assertEqual(env.generation_count, 3)

    def test_invalid_mesh_cannot_exploit_high_quality_metrics(self):
        evaluator = FakeEvaluator(
            status="passed",
            metrics={"min_shape_quality": 1.0, "shape_quality_p05": 1.0,
                     "low_shape_quality_fraction": 0.0, "triangles": 1,
                     "analytic_area_error_mm2": 0.0, "inverted_triangles": 1},
            failures=[],
        )
        env = MeshMeshEnv((self.task,), self.root, evaluator=evaluator)
        env.reset(options={"task_id": self.task.task_id})
        _, reward, terminated, _, info = env.step(0)
        self.assertTrue(terminated)
        self.assertEqual(info["termination_reason"], "invalid_mesh")
        self.assertLess(reward, -1.0)

    def test_reward_is_sensitive_to_generation_cost(self):
        cheap = MeshMeshEnv((self.task,), self.root / "cheap", evaluator=FakeEvaluator(), cost_penalty=0.0)
        costly = MeshMeshEnv((self.task,), self.root / "costly", evaluator=FakeEvaluator(), cost_penalty=0.20)
        cheap.reset(options={"task_id": self.task.task_id})
        costly.reset(options={"task_id": self.task.task_id})
        cheap_reward = cheap.step(0)[1]
        costly_reward = costly.step(0)[1]
        self.assertAlmostEqual(cheap_reward - costly_reward, 0.20)

    def test_actions_control_parameters_and_algorithm(self):
        env = MeshMeshEnv((self.task,), self.root, evaluator=FakeEvaluator())
        env.reset(options={"task_id": self.task.task_id})
        initial = env._constraints()
        env.step(0)
        increased = env._constraints()
        self.assertGreater(increased["global_size_mm"], initial["global_size_mm"])
        env.reset(options={"task_id": self.task.task_id})
        env.step(4)
        switched = env._constraints()
        self.assertNotEqual(switched["algorithm"], initial["algorithm"])

    def test_cached_evaluator_reuses_real_candidate(self):
        evaluator = CachedSkillEvaluator(self.root / "cache")
        constraints = self.task.to_task().constraints.to_dict()
        first = evaluator.evaluate(self.task, constraints)
        second = evaluator.evaluate(self.task, constraints)
        self.assertFalse(first["cache_hit"])
        self.assertTrue(second["cache_hit"])
        self.assertEqual(first["status"], second["status"])
        self.assertEqual(first["metrics"], second["metrics"])


if __name__ == "__main__":
    unittest.main()
