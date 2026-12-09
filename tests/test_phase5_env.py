from pathlib import Path
import tempfile
import unittest

import numpy as np

from mesh_agent.benchmarks import BenchmarkCatalog
from mesh_agent.rl import CachedSkillEvaluator, MeshMeshEnv
from mesh_agent.rl.env import STATE_DIM_WITH_BEST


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

    def test_action_mask_tracks_parameter_boundaries(self):
        task = next(task for task in BenchmarkCatalog().tasks if task.task_id == "narrow-gap")
        env = MeshMeshEnv((task,), self.root, evaluator=FakeEvaluator(), allow_algorithm=False)
        env.reset(options={"task_id": task.task_id})

        mask = env.action_mask()
        self.assertEqual(mask.shape, (6,))
        self.assertEqual(mask.dtype, np.bool_)
        self.assertFalse(mask[2])
        self.assertTrue(mask[3])
        self.assertFalse(mask[4])
        self.assertFalse(mask[5])

        env.global_index = 0
        self.assertFalse(env.action_mask()[1])
        env.step(3)
        self.assertTrue(env.action_mask()[2])
        self.assertTrue(env.action_mask()[5])

    def test_extended_action_grid_is_optional(self):
        task = next(task for task in BenchmarkCatalog().tasks if task.task_id == "narrow-gap")
        legacy = MeshMeshEnv((task,), self.root, evaluator=FakeEvaluator())
        legacy.reset(options={"task_id": task.task_id})
        self.assertEqual(len(legacy.global_grid), 4)
        self.assertEqual(len(legacy.local_grids[task.case]), 4)
        self.assertEqual(legacy.global_index, 1)
        self.assertEqual(legacy.local_index, 3)

        extended = MeshMeshEnv((task,), self.root, evaluator=FakeEvaluator(), extended_action_grid=True)
        extended.reset(options={"task_id": task.task_id})
        self.assertEqual(len(extended.global_grid), 5)
        self.assertEqual(len(extended.local_grids[task.case]), 7)
        self.assertEqual(extended.global_index, 2)
        self.assertEqual(extended.local_index, 6)
        constraints = extended._constraints()
        self.assertEqual(constraints["global_size_mm"], 3.5)
        self.assertEqual(constraints["local_size_mm"], 0.75)

    def test_extended_grid_actions_are_not_marked_invalid(self):
        task = next(task for task in BenchmarkCatalog().tasks if task.task_id == "narrow-gap")
        env = MeshMeshEnv(
            (task,),
            self.root,
            evaluator=FakeEvaluator(status="passed", failures=[]),
            terminate_on_pass=False,
            extended_action_grid=True,
        )
        env.reset(options={"task_id": task.task_id})
        for action in (1, 1, 3):
            _, _, terminated, _, _ = env.step(action)
        self.assertTrue(terminated)
        self.assertEqual(env.invalid_actions, 0)
        self.assertEqual(env.generation_count, 3)
        self.assertEqual(env._constraints()["global_size_mm"], 2.5)
        self.assertEqual(env._constraints()["local_size_mm"], 0.55)

    def test_quality_reward_profile_changes_score(self):
        metrics = {
            "min_shape_quality": 0.80,
            "shape_quality_p05": 0.90,
            "low_shape_quality_fraction": 0.0,
            "triangles": 100,
            "analytic_area_error_mm2": 0.0,
        }
        balanced = MeshMeshEnv((self.task,), self.root, evaluator=FakeEvaluator(), reward_profile="balanced")
        quality = MeshMeshEnv((self.task,), self.root, evaluator=FakeEvaluator(), reward_profile="quality")
        self.assertGreater(quality._j(metrics), balanced._j(metrics))

    def test_local_first_mask_restricts_initial_action(self):
        task = next(task for task in BenchmarkCatalog().tasks if task.task_id == "narrow-gap")
        env = MeshMeshEnv(
            (task,),
            self.root,
            evaluator=FakeEvaluator(),
            terminate_on_pass=False,
            local_first=True,
        )
        env.reset(options={"task_id": task.task_id})
        np.testing.assert_array_equal(env.action_mask(), [False, False, False, True, False, False])
        env.step(3)
        self.assertTrue(env.action_mask()[0])
        self.assertTrue(env.action_mask()[2])
        self.assertTrue(env.action_mask()[4])
        self.assertFalse(env.action_mask()[5])

    def test_best_so_far_state_is_optional_and_updates(self):
        default_env = MeshMeshEnv((self.task,), self.root, evaluator=FakeEvaluator())
        self.assertEqual(default_env.observation_space.shape, (26,))

        env = MeshMeshEnv(
            (self.task,),
            self.root,
            evaluator=FakeEvaluator(status="passed", failures=[]),
            terminate_on_pass=False,
            include_best_state=True,
        )
        observation, _ = env.reset(options={"task_id": self.task.task_id})
        self.assertEqual(observation.shape, (STATE_DIM_WITH_BEST,))
        np.testing.assert_array_equal(observation[-8:], np.zeros(8))

        observation, _, _, _, _ = env.step(0)
        self.assertEqual(observation.shape, (STATE_DIM_WITH_BEST,))
        self.assertEqual(observation[-8], 1.0)
        self.assertEqual(observation[-7], 1.0)

    def test_terminal_best_reward_is_sparse_until_budget_end(self):
        env = MeshMeshEnv(
            (self.task,),
            self.root,
            evaluator=FakeEvaluator(status="passed", failures=[]),
            terminate_on_pass=False,
            reward_mode="terminal_best",
            cost_penalty=0.1,
        )
        env.reset(options={"task_id": self.task.task_id})
        _, first_reward, first_terminated, _, _ = env.step(0)
        _, second_reward, second_terminated, _, _ = env.step(4)
        _, final_reward, final_terminated, _, info = env.step(4)
        self.assertFalse(first_terminated)
        self.assertFalse(second_terminated)
        self.assertAlmostEqual(first_reward, -0.1)
        self.assertAlmostEqual(second_reward, -0.1)
        self.assertTrue(final_terminated)
        self.assertEqual(info["termination_reason"], "budget_exhausted")
        self.assertGreater(final_reward, 1.0)

    def test_invalid_reward_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            MeshMeshEnv((self.task,), self.root, evaluator=FakeEvaluator(), reward_mode="unknown")

    def test_fixed_horizon_continues_after_pass_and_uses_three_generations(self):
        env = MeshMeshEnv(
            (self.task,),
            self.root,
            evaluator=FakeEvaluator(status="passed", failures=[]),
            terminate_on_pass=False,
        )
        env.reset(options={"task_id": self.task.task_id})
        self.assertFalse(env.action_mask()[5])

        _, _, terminated, _, info = env.step(0)
        self.assertFalse(terminated)
        self.assertTrue(env.passed)
        self.assertEqual(env.remaining, 2)
        self.assertEqual(info["termination_reason"], "continue")

        env.step(4)
        _, _, terminated, _, info = env.step(4)
        self.assertTrue(terminated)
        self.assertEqual(info["termination_reason"], "budget_exhausted")
        self.assertEqual(env.generation_count, 3)
        self.assertTrue(env.passed)
        self.assertIsNotNone(env.best_candidate)

    def test_fixed_horizon_keeps_best_passed_candidate(self):
        class SequenceEvaluator:
            def __init__(self):
                self.records = iter([
                    {"status": "passed", "metrics": {"min_shape_quality": 0.60,
                     "shape_quality_p05": 0.65, "low_shape_quality_fraction": 0.0,
                     "triangles": 120, "analytic_area_error_mm2": 0.0},
                     "failures": [], "cache_hit": False, "actual_cost_s": 0.0},
                    {"status": "passed", "metrics": {"min_shape_quality": 0.90,
                     "shape_quality_p05": 0.95, "low_shape_quality_fraction": 0.0,
                     "triangles": 140, "analytic_area_error_mm2": 0.0},
                     "failures": [], "cache_hit": False, "actual_cost_s": 0.0},
                    {"status": "passed", "metrics": {"min_shape_quality": 0.70,
                     "shape_quality_p05": 0.75, "low_shape_quality_fraction": 0.0,
                     "triangles": 130, "analytic_area_error_mm2": 0.0},
                     "failures": [], "cache_hit": False, "actual_cost_s": 0.0},
                ])

            def evaluate(self, task, constraints):
                return next(self.records)

        env = MeshMeshEnv((self.task,), self.root, evaluator=SequenceEvaluator(), terminate_on_pass=False)
        env.reset(options={"task_id": self.task.task_id})
        for _ in range(3):
            env.step(4)
        self.assertEqual(env.best_candidate["metrics"]["min_shape_quality"], 0.90)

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
