from pathlib import Path
import tempfile
import unittest

from mesh_agent.benchmarks import BenchmarkCatalog
from mesh_agent.rl import (
    EARLY_STOPPING_VARIANTS,
    MeshMeshEnv,
    QNetwork,
    evaluate_policy_with_stopping,
    run_early_stopping_experiment,
    should_stop,
)


def _metrics(min_quality, p05, triangles=100):
    return {
        "min_shape_quality": min_quality,
        "shape_quality_p05": p05,
        "low_shape_quality_fraction": 0.0,
        "triangles": triangles,
        "analytic_area_error_mm2": 0.0,
    }


class SequenceEvaluator:
    def __init__(self, candidates):
        self.candidates = list(candidates)
        self.calls = 0

    def evaluate(self, task, constraints):
        candidate = self.candidates[min(self.calls, len(self.candidates) - 1)]
        self.calls += 1
        return {**candidate, "cache_hit": False, "actual_cost_s": 0.0}


def _passed(min_quality, p05):
    return {"status": "passed", "metrics": _metrics(min_quality, p05), "failures": []}


def _failed(min_quality=0.4, p05=0.5):
    return {
        "status": "failed",
        "metrics": _metrics(min_quality, p05),
        "failures": ["Triangle count exceeds limit"],
    }


class EarlyStopRuleTests(unittest.TestCase):
    def test_never_stops_without_a_passed_best_candidate(self):
        trajectory = [
            {"generation": 1, "best_passed": False, "best_j": 0.5},
            {"generation": 2, "best_passed": False, "best_j": 0.5},
        ]
        for rule in EARLY_STOPPING_VARIANTS.values():
            self.assertFalse(should_stop(rule, trajectory))
        self.assertFalse(should_stop(EARLY_STOPPING_VARIANTS["first_pass"], []))

    def test_value_threshold_stops_at_first_generation(self):
        rule = EARLY_STOPPING_VARIANTS["value_marginal"]
        trajectory = [{"generation": 1, "best_passed": True, "best_j": 0.7}]
        self.assertTrue(should_stop(rule, trajectory))

    def test_marginal_requires_previous_passed_best(self):
        rule = EARLY_STOPPING_VARIANTS["marginal"]
        first_pass_now = [
            {"generation": 1, "best_passed": False, "best_j": 0.55},
            {"generation": 2, "best_passed": True, "best_j": 0.60},
        ]
        self.assertFalse(should_stop(rule, first_pass_now))
        stalled = [
            {"generation": 1, "best_passed": True, "best_j": 0.60},
            {"generation": 2, "best_passed": True, "best_j": 0.605},
        ]
        self.assertTrue(should_stop(rule, stalled))
        improving = [
            {"generation": 1, "best_passed": True, "best_j": 0.60},
            {"generation": 2, "best_passed": True, "best_j": 0.65},
        ]
        self.assertFalse(should_stop(rule, improving))


class EarlyStoppingEvaluationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-early-stop-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.task = next(
            task for task in BenchmarkCatalog().tasks if task.task_id == "rectangle-tight"
        )
        self.network = QNetwork(34, 6, 64, seed=1)

    def _evaluate(self, candidates, variant):
        env = MeshMeshEnv(
            (self.task,),
            self.root,
            evaluator=SequenceEvaluator(candidates),
            reward_mode="incremental",
            include_best_state=True,
            terminate_on_pass=False,
            reward_profile="quality",
            extended_action_grid=True,
        )
        result = evaluate_policy_with_stopping(
            env, self.network, EARLY_STOPPING_VARIANTS[variant], episodes_per_task=1
        )
        return result["records"][0]

    def test_fixed_3_uses_full_budget(self):
        record = self._evaluate([_passed(0.6, 0.65)], "fixed_3")
        self.assertEqual(record["generations_used"], 3)
        self.assertFalse(record["early_stopped"])
        self.assertEqual(record["first_pass_generation"], 1)

    def test_first_pass_stops_at_first_passed_candidate(self):
        record = self._evaluate([_failed(), _passed(0.6, 0.65), _passed(0.9, 0.95)], "first_pass")
        self.assertEqual(record["generations_used"], 2)
        self.assertTrue(record["early_stopped"])
        self.assertTrue(record["success"])
        self.assertEqual(record["first_pass_generation"], 2)

    def test_marginal_stops_when_best_candidate_stalls(self):
        record = self._evaluate([_passed(0.6, 0.65), _passed(0.6, 0.65)], "marginal")
        self.assertEqual(record["generations_used"], 2)
        self.assertTrue(record["early_stopped"])

    def test_value_marginal_stops_on_high_value_first_candidate(self):
        record = self._evaluate([_passed(0.9, 0.95)], "value_marginal")
        self.assertEqual(record["generations_used"], 1)
        self.assertTrue(record["early_stopped"])

    def test_no_variant_stops_on_failing_candidates(self):
        for variant in EARLY_STOPPING_VARIANTS:
            record = self._evaluate([_failed()], variant)
            self.assertEqual(record["generations_used"], 3)
            self.assertFalse(record["early_stopped"])
            self.assertFalse(record["success"])
            self.assertIsNone(record["first_pass_generation"])


class EarlyStoppingExperimentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-early-stop-exp-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_runner_smoke_builds_paired_variants(self):
        output = self.root / "experiment"
        summary = run_early_stopping_experiment(
            output,
            seeds=(1,),
            episodes=1,
            eval_episodes=1,
            variants=("fixed_3", "first_pass"),
        )
        self.assertEqual(summary["status"], "completed")
        comparison = summary["comparison"]
        self.assertEqual(set(comparison["variants"]), {"fixed_3", "first_pass"})
        self.assertIn("first_pass", comparison["paired_vs_fixed_3"])
        self.assertIn("first_pass", comparison["gate_results"])
        self.assertLessEqual(
            comparison["variants"]["first_pass"]["mean_generations"],
            comparison["variants"]["fixed_3"]["mean_generations"],
        )
        for variant in comparison["variants"].values():
            self.assertEqual(variant["empty_stops"], 0)
            self.assertLessEqual(variant["mean_generations"], 3.0)
        for filename in ("stopping_variants.json", "comparison.json", "summary.json"):
            self.assertTrue((output / filename).is_file())

    def test_unknown_variant_is_rejected_before_output_creation(self):
        output = self.root / "invalid"
        with self.assertRaises(ValueError):
            run_early_stopping_experiment(
                output, seeds=(1,), episodes=1, eval_episodes=1, variants=("unknown",)
            )
        self.assertFalse(output.exists())

    def test_extended_grid_is_required_before_output_creation(self):
        output = self.root / "legacy-grid"
        with self.assertRaises(ValueError):
            run_early_stopping_experiment(
                output, seeds=(1,), episodes=1, eval_episodes=1, extended_action_grid=False
            )
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
