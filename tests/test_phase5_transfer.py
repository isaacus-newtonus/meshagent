from pathlib import Path
import tempfile
import unittest

from mesh_agent.planar_evaluator import CASES
from mesh_agent.rl import (
    TRIPLE_HOLE_TRANSFER_TASKS,
    MeshMeshEnv,
    run_transfer_experiment,
    transfer_gate,
)
from mesh_agent.schemas import GeometrySpec


class FakeEvaluator:
    def __init__(self):
        self.calls = 0

    def evaluate(self, task, constraints):
        self.calls += 1
        return {
            "status": "passed",
            "metrics": {
                "min_shape_quality": 0.7,
                "shape_quality_p05": 0.8,
                "low_shape_quality_fraction": 0.0,
                "triangles": 300,
                "analytic_area_error_mm2": 0.0,
            },
            "failures": [],
            "cache_hit": False,
            "actual_cost_s": 0.01,
        }


class TransferFamilyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-transfer-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_triple_hole_family_is_registered_with_three_holes(self):
        cases = {task.case for task in TRIPLE_HOLE_TRANSFER_TASKS}
        self.assertEqual(
            cases,
            {"triple-hole-aligned", "triple-hole-staggered", "triple-hole-mixed"},
        )
        for case in cases:
            self.assertEqual(len(CASES[case].holes), 3)
            self.assertEqual(GeometrySpec.from_case(case).features["hole_count"], 3)
        for task in TRIPLE_HOLE_TRANSFER_TASKS:
            self.assertEqual(task.max_triangles, 700)
            self.assertAlmostEqual(task.min_shape_quality, 0.65)

    def test_env_runs_on_transfer_case_with_hole_local_grid(self):
        task = TRIPLE_HOLE_TRANSFER_TASKS[0]
        env = MeshMeshEnv(
            (task,),
            self.root,
            evaluator=FakeEvaluator(),
            terminate_on_pass=False,
            include_best_state=True,
            extended_action_grid=True,
        )
        self.assertEqual(env.local_grids[task.case], (0.60, 0.75, 0.90, 1.05))
        observation, info = env.reset(options={"task_id": task.task_id})
        self.assertEqual(observation.shape, (34,))
        self.assertEqual(info["task_id"], task.task_id)
        _, _, terminated, _, _ = env.step(0)
        self.assertFalse(terminated)
        self.assertEqual(env.generation_count, 1)


class TransferGateTests(unittest.TestCase):
    def _summary(self, success, quality, generations):
        return {
            "success_rate": success,
            "mean_min_shape_quality": quality,
            "mean_generations": generations,
        }

    def test_gate_passes_only_when_both_metrics_beat_expert(self):
        expert = self._summary(1.0, 0.69, 2.0)
        rl = self._summary(1.0, 0.71, 1.5)
        self.assertTrue(transfer_gate(rl, expert)["passed"])

    def test_gate_fails_on_quality_or_generations_or_success(self):
        expert = self._summary(1.0, 0.69, 2.0)
        self.assertFalse(transfer_gate(self._summary(1.0, 0.68, 1.5), expert)["passed"])
        self.assertFalse(transfer_gate(self._summary(1.0, 0.71, 2.0), expert)["passed"])
        self.assertFalse(transfer_gate(self._summary(0.99, 0.71, 1.5), expert)["passed"])
        self.assertFalse(transfer_gate(self._summary(1.0, 0.69, 1.5), expert)["passed"])


class TransferExperimentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-transfer-exp-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_runner_smoke_completes_with_gate(self):
        output = self.root / "experiment"
        summary = run_transfer_experiment(
            output, seeds=(1,), episodes=1, eval_episodes=1, baseline_repeats=1
        )
        self.assertEqual(summary["status"], "completed")
        comparison = summary["comparison"]
        self.assertEqual(
            set(comparison["strategies"]),
            {"rl_fixed_3", "rl_first_pass", "fixed", "expert", "random", "bayesian"},
        )
        self.assertIn("passed", comparison["gate"])
        self.assertEqual(set(comparison["gate"]["checks"]), {
            "success_rate_not_below_expert",
            "mean_min_shape_quality_strictly_above_expert",
            "mean_generations_strictly_below_expert",
        })
        self.assertTrue((output / "comparison.json").is_file())
        self.assertTrue((output / "summary.json").is_file())

    def test_extended_grid_is_required_before_output_creation(self):
        output = self.root / "legacy-grid"
        with self.assertRaises(ValueError):
            run_transfer_experiment(output, seeds=(1,), episodes=1, extended_action_grid=False)
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
