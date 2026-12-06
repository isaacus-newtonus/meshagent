"""Regression checks for Phase 9 benchmark aggregation."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mesh_agent.physics.phase9_benchmark import run, wilson_interval
from mesh_agent.physics.phase9_gate import run as run_gate

ROOT = Path(__file__).resolve().parents[1]


class Phase9BenchmarkTests(unittest.TestCase):
    def test_wilson_interval_bounds(self):
        low, high = wilson_interval(0, 10)
        self.assertAlmostEqual(low, 0.0)
        self.assertGreater(high, 0.0)
        low, high = wilson_interval(10, 10)
        self.assertLess(low, 1.0)
        self.assertAlmostEqual(high, 1.0)

    def test_phase9_gate_passes(self):
        with TemporaryDirectory() as directory:
            report = run_gate(Path(directory) / "gate", ROOT)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["summary"]["accepted_faults"], 0)
        self.assertTrue(all(check["status"] == "passed" for check in report["case_checks"]))

    def test_benchmark_aggregates_phase9_evidence(self):
        with TemporaryDirectory() as directory:
            report = run(Path(directory) / "benchmark", ROOT)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["case_count"], 8)
        self.assertEqual(report["summary"]["accepted_faults"], 0)
        self.assertGreater(report["metrics"]["automatic_region_coverage"]["value"], 0.9)
        self.assertGreater(report["metrics"]["fault_rejection_rate"]["value"], 0.9)


if __name__ == "__main__":
    unittest.main()
