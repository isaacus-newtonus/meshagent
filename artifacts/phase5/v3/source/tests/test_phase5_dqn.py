from pathlib import Path
import tempfile
import unittest

import numpy as np

from mesh_agent.benchmarks import BenchmarkCatalog
from mesh_agent.rl import MeshMeshEnv
from mesh_agent.rl.dqn import DQNConfig, QNetwork, evaluate_policy, train_dqn
from mesh_agent.rl.experiment import ExperimentConfig, run_experiment


class FakeCachedEvaluator:
    def __init__(self):
        self.cache = {}

    def evaluate(self, task, constraints):
        key = (task.task_id, constraints["global_size_mm"], constraints["local_size_mm"], constraints["algorithm"])
        if key not in self.cache:
            self.cache[key] = {"status": "passed", "metrics": {
                "min_shape_quality": 0.5, "shape_quality_p05": 0.6,
                "low_shape_quality_fraction": 0.0, "triangles": 120,
                "analytic_area_error_mm2": 0.0}, "failures": [], "cache_hit": False,
                "actual_cost_s": 0.0}
        return {**self.cache[key], "cache_hit": True, "actual_cost_s": 0.0}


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

    def test_greedy_evaluation_returns_task_metrics(self):
        env = MeshMeshEnv((self.task,), self.root, evaluator=FakeCachedEvaluator())
        network = QNetwork(env.observation_space.shape[0], env.action_space.n, hidden_size=8, seed=1)
        result = evaluate_policy(env, network, episodes_per_task=2)
        self.assertEqual(result["tasks"][self.task.task_id]["episodes"], 2)
        self.assertIn("success_rate", result["tasks"][self.task.task_id])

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
