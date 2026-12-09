from pathlib import Path
import tempfile
import unittest

from mesh_agent.rl import ABLATION_GROUPS, run_reward_state_ablation


class RewardStateAblationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-ablation-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_ablation_runner_builds_2x2_groups(self):
        output = self.root / "ablation"
        summary = run_reward_state_ablation(output, seeds=(1,), episodes=1, eval_episodes=1)

        self.assertEqual(summary["status"], "completed")
        comparison = summary["comparison"]
        self.assertEqual(set(comparison["groups"]), set(ABLATION_GROUPS))
        self.assertEqual(comparison["group_definitions"]["A"]["observation_dim"], 26)
        self.assertEqual(comparison["group_definitions"]["B"]["observation_dim"], 26)
        self.assertEqual(comparison["group_definitions"]["C"]["observation_dim"], 34)
        self.assertEqual(comparison["group_definitions"]["D"]["observation_dim"], 34)
        self.assertEqual(set(comparison["paired_vs_A"]), {"B", "C", "D"})
        for group in comparison["groups"].values():
            self.assertEqual(group["runs"], 2)
            self.assertEqual(group["mean_generations"], 3.0)
            self.assertEqual(group["mean_invalid_actions"], 0.0)
        self.assertEqual(summary["independent_acceptance"]["status"], "passed")
        self.assertTrue((output / "groups.json").is_file())
        self.assertTrue((output / "comparison.json").is_file())
        self.assertTrue((output / "summary.json").is_file())

    def test_unknown_group_is_rejected_before_output_creation(self):
        output = self.root / "invalid"
        with self.assertRaises(ValueError):
            run_reward_state_ablation(output, seeds=(1,), episodes=1, eval_episodes=1, groups=("Z",))
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
