from pathlib import Path
import json
import tempfile
import unittest

import numpy as np

from mesh_agent.benchmarks import BenchmarkCatalog
from mesh_agent.rl import MeshMeshEnv
from mesh_agent.rl.dqn import DQNConfig, QNetwork, ReplayBuffer, evaluate_policy, train_dqn
from mesh_agent.rl.experiment import ExperimentConfig, run_experiment


class FakeCachedEvaluator:
    def __init__(self, actual_cost_s=0.0, charge_on_hit=False):
        self.cache = {}
        self.actual_cost_s = actual_cost_s
        self.charge_on_hit = charge_on_hit

    def evaluate(self, task, constraints):
        key = (task.task_id, constraints["global_size_mm"], constraints["local_size_mm"], constraints["algorithm"])
        if key not in self.cache:
            self.cache[key] = {"status": "passed", "metrics": {
                "min_shape_quality": 0.5, "shape_quality_p05": 0.6,
                "low_shape_quality_fraction": 0.0, "triangles": 120,
                "analytic_area_error_mm2": 0.0}, "failures": [], "cache_hit": False,
                "actual_cost_s": self.actual_cost_s}
        return {
            **self.cache[key],
            "cache_hit": True,
            "actual_cost_s": self.actual_cost_s if self.charge_on_hit else 0.0,
        }


class PreferredActionNetwork:
    def __init__(self, preferred_action):
        self.preferred_action = preferred_action

    def predict(self, states):
        states = np.atleast_2d(states)
        values = np.zeros((len(states), 6), dtype=np.float32)
        values[:, 0] = 1.0
        values[:, self.preferred_action] = 10.0
        return values


class Phase5TrainingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-dqn-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.task = next(task for task in BenchmarkCatalog().tasks if task.task_id == "rectangle-easy")

    def test_q_network_save_load_and_learning(self):
        network = QNetwork(4, 2, hidden_size=8, seed=1)
        states = np.random.default_rng(1).normal(size=(8, 4))
        before = network.predict(states)
        network.train_batch(states, np.zeros(8, dtype=int), np.ones(8), learning_rate=0.01)
        after = network.predict(states)
        self.assertFalse(np.allclose(before, after))
        path = self.root / "network.npz"
        network.save(path)
        loaded = QNetwork.load(path, 4, 2, hidden_size=8)
        self.assertTrue(np.allclose(after, loaded.predict(states)))

    def test_train_dqn_writes_checkpoint_and_curve(self):
        env = MeshMeshEnv((self.task,), self.root, evaluator=FakeCachedEvaluator())
        summary = train_dqn(env, DQNConfig(episodes=20, batch_size=8, buffer_size=100, target_update=5),
                            1, self.root / "training")
        self.assertEqual(summary["episodes"], 20)
        self.assertTrue((self.root / "training/q_network.npz").is_file())
        lines = (self.root / "training/learning_curve.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 20)

    def test_train_dqn_accumulates_actual_candidate_cost(self):
        env = MeshMeshEnv((self.task,), self.root, evaluator=FakeCachedEvaluator(actual_cost_s=0.25, charge_on_hit=True))
        config = DQNConfig(
            episodes=3,
            epsilon_start=0.0,
            epsilon_end=0.0,
            batch_size=8,
            buffer_size=100,
            target_update=5,
        )
        summary = train_dqn(env, config, 2, self.root / "cost-training")
        self.assertAlmostEqual(summary["actual_candidate_cost_s"], 0.75)

    def test_greedy_evaluation_returns_task_metrics(self):
        env = MeshMeshEnv((self.task,), self.root, evaluator=FakeCachedEvaluator())
        network = QNetwork(env.observation_space.shape[0], env.action_space.n, hidden_size=8, seed=1)
        result = evaluate_policy(env, network, episodes_per_task=2)
        self.assertEqual(result["tasks"][self.task.task_id]["episodes"], 2)
        self.assertIn("success_rate", result["tasks"][self.task.task_id])

    def test_replay_buffer_preserves_next_action_mask(self):
        buffer = ReplayBuffer(2)
        mask = np.asarray([True, False, True, False, True, True])
        buffer.add(np.zeros(4), 0, 1.0, np.ones(4), False, mask)
        _, _, _, _, _, sampled_mask = buffer.sample(1, np.random.default_rng(1))
        np.testing.assert_array_equal(sampled_mask[0], mask)

    def test_greedy_evaluation_masks_invalid_preferred_action(self):
        task = next(task for task in BenchmarkCatalog().tasks if task.task_id == "narrow-gap")
        env = MeshMeshEnv((task,), self.root, evaluator=FakeCachedEvaluator())
        result = evaluate_policy(env, PreferredActionNetwork(2), episodes_per_task=1)
        record = result["records"][0]
        self.assertTrue(record["success"])
        self.assertEqual(record["invalid_actions"], 0)
        self.assertEqual(record["termination_reason"], "passed")

    def test_fixed_horizon_evaluation_uses_full_budget(self):
        env = MeshMeshEnv((self.task,), self.root, evaluator=FakeCachedEvaluator(), terminate_on_pass=False)
        result = evaluate_policy(env, PreferredActionNetwork(4), episodes_per_task=1)
        record = result["records"][0]
        self.assertTrue(record["success"])
        self.assertEqual(record["steps"], 3)
        self.assertEqual(record["invalid_actions"], 0)
        self.assertEqual(record["termination_reason"], "budget_exhausted")

    def test_double_dqn_and_learning_rate_decay_run(self):
        env = MeshMeshEnv((self.task,), self.root, evaluator=FakeCachedEvaluator())
        config = DQNConfig(
            episodes=2,
            batch_size=8,
            buffer_size=100,
            target_update=5,
            double_dqn=True,
            learning_rate_end=1e-4,
        )
        output = self.root / "double-dqn"
        summary = train_dqn(env, config, 1, output)
        self.assertTrue(summary["config"]["double_dqn"])
        self.assertEqual(summary["config"]["learning_rate_end"], 1e-4)
        lines = (output / "learning_curve.jsonl").read_text(encoding="utf-8").splitlines()
        first = json.loads(lines[0])
        last = json.loads(lines[-1])
        self.assertAlmostEqual(first["learning_rate"], 1e-3)
        self.assertAlmostEqual(last["learning_rate"], 1e-4)

    def test_curriculum_switches_tasks_between_stages(self):
        second = next(task for task in BenchmarkCatalog().tasks if task.task_id == "single-hole-easy")
        env = MeshMeshEnv((self.task,), self.root, evaluator=FakeCachedEvaluator())
        config = DQNConfig(episodes=2, batch_size=8, buffer_size=100, target_update=5)
        output = self.root / "curriculum"
        summary = train_dqn(
            env,
            config,
            1,
            output,
            curriculum=((0.5, (self.task,)), (1.0, (self.task, second))),
        )
        lines = (output / "learning_curve.jsonl").read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines]
        self.assertEqual([record["curriculum_stage"] for record in records], [0, 1])
        self.assertEqual([record["curriculum_task_count"] for record in records], [1, 2])
        self.assertEqual(len(summary["curriculum"]), 2)

    def test_evaluate_policy_records_action_diagnostics(self):
        env = MeshMeshEnv((self.task,), self.root, evaluator=FakeCachedEvaluator(), terminate_on_pass=False)
        result = evaluate_policy(env, PreferredActionNetwork(4), episodes_per_task=1)
        record = result["records"][0]
        self.assertEqual(record["actions"], [4, 4, 4])
        self.assertEqual(record["action_counts"], {"4": 3})
        self.assertEqual(result["tasks"][self.task.task_id]["action_counts"], {"4": 3})

    def test_experiment_smoke_with_frozen_splits(self):
        catalog = BenchmarkCatalog()
        train = catalog.by_split("train")[0]
        validation = catalog.by_split("validation")[0]
        test = catalog.by_split("test")[0]
        small_catalog = BenchmarkCatalog((train, validation, test))
        config = ExperimentConfig(seeds=(1,), episodes=5, eval_episodes=2,
                                  ablation_episodes=2, run_ablations=False)
        baseline_path = self.root / "phase4_baseline.json"
        baseline_path.write_text('{"metrics": {}}', encoding="utf-8")
        summary = run_experiment(small_catalog, self.root / "experiment",
                                 baseline_path, config)
        self.assertEqual(summary["status"], "completed")
        self.assertEqual(summary["selected_seed_by_validation"], 1)
        self.assertEqual(summary["real_llm_only"], "NOT RUN")


if __name__ == "__main__":
    unittest.main()
