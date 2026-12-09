from pathlib import Path
import tempfile
import unittest

import numpy as np

from mesh_agent.rl import MeshMeshEnv, TOY_TASKS, ToyMeshEvaluator, run_toy_experiment


class ToyMeshEnvironmentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-toy-rl-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.task = TOY_TASKS[0]

    def test_evaluator_is_deterministic_and_cached(self):
        evaluator = ToyMeshEvaluator()
        constraints = self.task.to_task().constraints.to_dict()
        first = evaluator.evaluate(self.task, constraints)
        second = evaluator.evaluate(self.task, constraints)

        self.assertFalse(first["cache_hit"])
        self.assertTrue(second["cache_hit"])
        self.assertEqual(first["metrics"], second["metrics"])
        self.assertEqual(evaluator.evaluations, 1)
        self.assertEqual(evaluator.cache_hits, 1)
        self.assertEqual(len(evaluator.cache), 1)

        first["metrics"]["triangles"] = -1
        third = evaluator.evaluate(self.task, constraints)
        self.assertGreater(third["metrics"]["triangles"], 0)

    def test_evaluator_distinguishes_bad_and_good_parameters(self):
        evaluator = ToyMeshEvaluator()
        constraints = self.task.to_task().constraints.to_dict()
        bad = evaluator.evaluate(self.task, constraints)
        self.assertEqual(bad["status"], "failed")
        self.assertTrue(bad["failures"])

        constraints["global_size_mm"] = 4.0
        constraints["local_size_mm"] = 1.0
        good = evaluator.evaluate(self.task, constraints)
        self.assertEqual(good["status"], "passed")
        self.assertEqual(good["failures"], [])
        self.assertGreater(good["metrics"]["min_shape_quality"], bad["metrics"]["min_shape_quality"])

    def test_toy_tasks_keep_train_validation_test_separation(self):
        self.assertEqual(
            [task.split for task in TOY_TASKS],
            ["train", "train", "validation", "test"],
        )
        self.assertEqual(len({task.case for task in TOY_TASKS}), len(TOY_TASKS))

    def test_existing_mesh_environment_contract_is_preserved(self):
        env = MeshMeshEnv((self.task,), self.root, evaluator=ToyMeshEvaluator())
        observation, info = env.reset(seed=1)
        self.assertEqual(observation.shape, (26,))
        self.assertEqual(observation.dtype, np.float32)
        self.assertEqual(info["task_id"], self.task.task_id)

        _, reward, terminated, truncated, info = env.step(0)
        self.assertTrue(terminated)
        self.assertFalse(truncated)
        self.assertTrue(env.passed)
        self.assertEqual(info["termination_reason"], "passed")
        self.assertGreater(reward, 1.0)

    def test_toy_experiment_writes_training_and_evaluation_artifacts(self):
        output = self.root / "experiment"
        summary = run_toy_experiment(output, seed=1, episodes=5, eval_episodes=2)

        self.assertEqual(summary["status"], "completed")
        self.assertEqual(summary["scope"], "toy deterministic mesh decision")
        self.assertEqual(summary["training"]["episodes"], 5)
        self.assertTrue((output / "training" / "q_network.npz").is_file())
        self.assertTrue((output / "training" / "learning_curve.jsonl").is_file())
        self.assertTrue((output / "validation.json").is_file())
        self.assertTrue((output / "test.json").is_file())
        self.assertTrue((output / "summary.json").is_file())
        self.assertIn("Toy metrics are synthetic", summary["limitations"][0])


if __name__ == "__main__":
    unittest.main()
