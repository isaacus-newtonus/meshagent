from pathlib import Path
import tempfile
import unittest

from mesh_agent.benchmarks.phase10_gate import run
from mesh_agent.benchmarks.phase10_runner import _paired, _wilson


class Phase10GateTests(unittest.TestCase):
    def test_wilson_interval_bounds(self):
        low = _wilson(0, 4)
        high = _wilson(4, 4)
        self.assertEqual(low[0], 0.0)
        self.assertGreater(low[1], 0.4)
        self.assertEqual(high[1], 1.0)
        self.assertLess(high[0], 1.0)

    def test_paired_comparison_counts_wins_losses_and_ties(self):
        left = [{"task_id": "a", "safe_success": True, "elapsed_s": 2.0},
                {"task_id": "b", "safe_success": False, "elapsed_s": 1.0}]
        right = [{"task_id": "a", "safe_success": False, "elapsed_s": 1.0},
                 {"task_id": "b", "safe_success": False, "elapsed_s": 1.0}]
        result = _paired(left, right)
        self.assertEqual(result["wins"], 1)
        self.assertEqual(result["losses"], 0)
        self.assertEqual(result["ties"], 1)
        self.assertEqual(result["mean_safe_success_difference"], 0.5)

    def test_phase10_gate_passes_repository_benchmark(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            report = run(Path(directory) / "gate", root / "artifacts/phase10/v2")
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["real_llm"]["status"], "NOT RUN")
        self.assertTrue(all(check["status"] == "passed" for check in report["checks"]))

    def test_phase10_real_model_gate_records_failure(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            report = run(Path(directory) / "gate", root / "artifacts/phase10/real-qwen3-4b-v4")
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["real_llm"]["status"], "completed")
        self.assertIn("severe_negatives_blocked",
                      [check["name"] for check in report["checks"] if check["status"] == "failed"])

    def test_phase10_flat_draft_real_model_gate_passes(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            report = run(Path(directory) / "gate", root / "artifacts/phase10/real-qwen3-4b-v6")
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["real_llm"]["status"], "completed")
        self.assertTrue(all(check["status"] == "passed" for check in report["checks"]))


if __name__ == "__main__":
    unittest.main()
