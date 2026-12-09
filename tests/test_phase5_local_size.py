from pathlib import Path
import tempfile
import unittest

from mesh_agent.rl import LOCAL_SIZE_VARIANTS, run_local_size_experiment


class LocalSizeExperimentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-local-size-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_local_size_runner_builds_four_variants(self):
        output = self.root / "experiment"
        summary = run_local_size_experiment(output, seeds=(1,), episodes=1, eval_episodes=1)

        self.assertEqual(summary["status"], "completed")
        comparison = summary["comparison"]
        self.assertEqual(set(comparison["variants"]), set(LOCAL_SIZE_VARIANTS))
        self.assertEqual(set(comparison["paired_vs_control"]), {"quality_reward", "local_first", "quality_local_first"})
        for variant in comparison["variants"].values():
            self.assertEqual(variant["mean_generations"], 3.0)
            self.assertEqual(variant["mean_invalid_actions"], 0.0)
            self.assertIn("action_counts", variant)
        self.assertEqual(summary["independent_acceptance"]["status"], "passed")
        self.assertTrue((output / "variants.json").is_file())
        self.assertTrue((output / "comparison.json").is_file())
        self.assertTrue((output / "summary.json").is_file())

    def test_unknown_variant_is_rejected_before_output_creation(self):
        output = self.root / "invalid"
        with self.assertRaises(ValueError):
            run_local_size_experiment(output, seeds=(1,), episodes=1, eval_episodes=1, variants=("unknown",))
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
