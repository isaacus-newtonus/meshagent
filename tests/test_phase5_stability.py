from pathlib import Path
import tempfile
import unittest

from mesh_agent.rl import STABILITY_VARIANTS, run_training_stability_experiment


class TrainingStabilityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-stability-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_stability_runner_builds_group_c_variants(self):
        output = self.root / "stability"
        summary = run_training_stability_experiment(output, seeds=(1,), episodes=1, eval_episodes=1)

        self.assertEqual(summary["status"], "completed")
        comparison = summary["comparison"]
        self.assertEqual(comparison["base_config"]["reward_mode"], "incremental")
        self.assertTrue(comparison["base_config"]["include_best_state"])
        self.assertFalse(comparison["base_config"]["terminate_on_pass"])
        self.assertEqual(set(comparison["variants"]), set(STABILITY_VARIANTS))
        self.assertEqual(set(comparison["paired_vs_standard"]), {"double_dqn", "slow_target", "lr_decay"})
        for variant in comparison["variants"].values():
            self.assertEqual(variant["mean_generations"], 3.0)
            self.assertEqual(variant["mean_invalid_actions"], 0.0)
            self.assertEqual(variant["tail_success_rate"], 1.0)
        self.assertEqual(summary["independent_acceptance"]["status"], "passed")
        self.assertTrue((output / "variants.json").is_file())
        self.assertTrue((output / "comparison.json").is_file())
        self.assertTrue((output / "summary.json").is_file())

    def test_unknown_variant_is_rejected_before_output_creation(self):
        output = self.root / "invalid"
        with self.assertRaises(ValueError):
            run_training_stability_experiment(output, seeds=(1,), episodes=1, eval_episodes=1, variants=("unknown",))
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
