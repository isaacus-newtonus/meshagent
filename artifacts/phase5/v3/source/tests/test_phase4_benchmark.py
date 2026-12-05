from pathlib import Path
import tempfile
import unittest

from mesh_agent.benchmarks import (
    BASELINES,
    BenchmarkCatalog,
    BenchmarkRunConfig,
    BenchmarkRunner,
    BenchmarkTask,
)
from mesh_agent.benchmarks.baselines import BaselineResult, CandidateRun, RandomSearchBaseline
from mesh_agent.benchmarks.metrics import parameter_response, repeatability, summarize_results


class Phase4BenchmarkTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-benchmark-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_catalog_is_frozen_and_leakage_free(self):
        catalog = BenchmarkCatalog()
        self.assertEqual(len(catalog.tasks), 8)
        self.assertTrue(catalog.leakage_check()["passed"])
        self.assertEqual(catalog.config_hash(), catalog.config_hash())
        self.assertEqual({task.case for task in catalog.by_split("test")}, {"l-shape", "narrow-gap"})

    def test_baselines_respect_generation_budget(self):
        catalog = BenchmarkCatalog()
        task = next(task for task in catalog.tasks if task.task_id == "rectangle-tight")
        for name, factory in BASELINES.items():
            with self.subTest(baseline=name):
                result = factory().run(task, self.root / name)
                self.assertLessEqual(result.generations, 3)
                self.assertLessEqual(result.tool_calls, 40)
                self.assertTrue(result.candidates)
                self.assertIn(result.status, {"passed", "failed"})

    def test_random_search_is_reproducible(self):
        catalog = BenchmarkCatalog()
        task = next(task for task in catalog.tasks if task.task_id == "rectangle-tight")
        first = RandomSearchBaseline(seed=1, candidates=3).run(task, self.root / "random-1")
        second = RandomSearchBaseline(seed=1, candidates=3).run(task, self.root / "random-2")
        self.assertEqual(first.status, second.status)
        self.assertEqual([candidate.constraints for candidate in first.candidates],
                         [candidate.constraints for candidate in second.candidates])
        self.assertEqual([candidate.metrics for candidate in first.candidates],
                         [candidate.metrics for candidate in second.candidates])

    def test_runner_writes_dataset_and_replays_sample(self):
        task = next(task for task in BenchmarkCatalog().tasks if task.task_id == "rectangle-tight")
        catalog = BenchmarkCatalog((task,))
        config = BenchmarkRunConfig(("fixed", "random"), repeats=2, seed=1)
        output = self.root / "benchmark"
        summary = BenchmarkRunner(catalog, config).run(output)
        self.assertEqual(summary["status"], "passed")
        self.assertEqual(summary["sampled_replay"]["status"], "passed")
        self.assertEqual(summary["real_llm_only"], "NOT RUN")
        lines = (output / "datasets/trajectories.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(len(lines), 8)
        self.assertTrue((output / "catalog.json").is_file())
        self.assertTrue((output / "datasets/benchmark_results.json").is_file())

    def test_metrics_and_parameter_response(self):
        candidates = [
            CandidateRun(1, "passed", {"global_size_mm": 3.0, "local_size_mm": 0.6},
                         {"min_shape_quality": 0.4, "shape_quality_p05": 0.3,
                          "low_shape_quality_fraction": 0.01, "triangles": 200,
                          "analytic_area_error_mm2": 0.0}, [], 1, 8, 0.1, "w", "r"),
            CandidateRun(2, "failed", {"global_size_mm": 4.0, "local_size_mm": 0.8},
                         {"min_shape_quality": 0.5, "shape_quality_p05": 0.4,
                          "low_shape_quality_fraction": 0.0, "triangles": 120,
                          "analytic_area_error_mm2": 0.0}, ["Triangle count 300 exceeds 250"], 1, 8, 0.1, "w", "r"),
        ]
        result = BaselineResult("random", "rectangle-tight", "passed", candidates[0].to_dict(),
                                candidates, 2, 16, 0.2, 0.2, config_hash="x")
        summary = summarize_results([result], BenchmarkCatalog())
        self.assertEqual(summary["random"]["success_rate"], 1.0)
        self.assertEqual(summary["random"]["generations"]["mean"], 2.0)
        response = parameter_response([result])
        self.assertEqual(response["candidate_count"], 2)
        self.assertIn("pearson", response["global_size_vs_triangles"])
        self.assertIn("random:rectangle-tight", repeatability([result]))


if __name__ == "__main__":
    unittest.main()
