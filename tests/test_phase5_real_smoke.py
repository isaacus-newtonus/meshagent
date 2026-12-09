from pathlib import Path
import tempfile
import unittest

from mesh_agent.benchmarks import BENCHMARK_TASKS
from mesh_agent.rl import (
    CachedSkillEvaluator,
    REAL_SMOKE_TASKS,
    run_best_candidate_experiment,
    run_real_smoke_experiment,
    verify_committed_meshes,
)


class RealMeshSmokeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-real-rl-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_cached_evaluator_statistics_and_independent_acceptance(self):
        task = next(task for task in BENCHMARK_TASKS if task.task_id == "rectangle-easy")
        evaluator = CachedSkillEvaluator(self.root / "cache")
        constraints = task.to_task().constraints.to_dict()
        first = evaluator.evaluate(task, constraints)
        second = evaluator.evaluate(task, constraints)

        self.assertEqual(first["status"], "passed")
        self.assertFalse(first["cache_hit"])
        self.assertTrue(second["cache_hit"])
        self.assertEqual(first["metrics"], second["metrics"])
        self.assertEqual(evaluator.evaluations, 1)
        self.assertEqual(evaluator.cache_hits, 1)

        acceptance = verify_committed_meshes(evaluator, self.root / "acceptance.json")
        self.assertEqual(acceptance["status"], "passed")
        self.assertEqual(acceptance["committed_meshes"], 1)
        self.assertEqual(acceptance["verified"], 1)
        self.assertEqual(acceptance["mismatches"], 0)
        record = acceptance["records"][0]
        self.assertEqual(record["independent_status"], "passed")
        self.assertTrue(Path(record["mesh"]).is_file())
        self.assertEqual(len(record["mesh_sha256"]), 64)

    def test_real_smoke_tasks_keep_frozen_splits(self):
        self.assertEqual(
            [task.split for task in REAL_SMOKE_TASKS],
            ["train", "train", "validation", "test"],
        )
        self.assertEqual(len({task.case for task in REAL_SMOKE_TASKS}), len(REAL_SMOKE_TASKS))

    def test_real_smoke_runner_writes_artifacts(self):
        output = self.root / "experiment"
        summary = run_real_smoke_experiment(output, seed=1, episodes=1, eval_episodes=1)

        self.assertEqual(summary["status"], "completed")
        self.assertEqual(summary["scope"], "real gmsh mesh decision smoke")
        self.assertGreaterEqual(summary["evaluator"]["cache_size"], 1)
        self.assertEqual(
            summary["independent_acceptance"]["verified"],
            summary["independent_acceptance"]["committed_meshes"],
        )
        comparison = summary["comparison"]
        self.assertEqual(comparison["generation_budget"], 3)
        self.assertEqual(comparison["repeats"], 1)
        self.assertEqual(set(comparison["baselines"]), {"fixed", "expert", "random", "bayesian"})
        for baseline in comparison["baselines"].values():
            self.assertEqual(baseline["runs"], 2)
            self.assertLessEqual(baseline["max_generations"], 3)
        self.assertEqual(comparison["baselines"]["fixed"]["mean_generations"], 1.0)
        self.assertEqual(comparison["baselines"]["random"]["mean_generations"], 3.0)
        self.assertEqual(comparison["baselines"]["bayesian"]["mean_generations"], 3.0)
        self.assertTrue(all(record["invalid_actions"] == 0 for record in summary["test"]["records"]))
        self.assertTrue((output / "training" / "q_network.npz").is_file())
        self.assertTrue((output / "comparison.json").is_file())
        self.assertTrue((output / "baselines" / "baselines.json").is_file())
        self.assertTrue((output / "independent_acceptance.json").is_file())
        self.assertTrue((output / "summary.json").is_file())

    def test_best_candidate_runner_uses_fixed_horizon(self):
        output = self.root / "best-candidate"
        summary = run_best_candidate_experiment(output, seeds=(1,), episodes=1, eval_episodes=1)

        self.assertEqual(summary["status"], "completed")
        self.assertEqual(summary["config"]["selection"], "best_candidate")
        comparison = summary["comparison"]
        self.assertEqual(comparison["generation_budget"], 3)
        self.assertEqual(comparison["rl"]["mean_generations"], 3.0)
        self.assertEqual(comparison["rl"]["mean_invalid_actions"], 0.0)
        self.assertEqual(set(comparison["baselines"]), {"fixed", "expert", "random", "bayesian"})
        self.assertTrue((output / "seeds" / "1" / "summary.json").is_file())
        self.assertTrue((output / "comparison.json").is_file())
        self.assertTrue((output / "summary.json").is_file())

    def test_invalid_episode_count_does_not_create_output(self):
        output = self.root / "invalid"
        with self.assertRaises(ValueError):
            run_real_smoke_experiment(output, episodes=0)
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
