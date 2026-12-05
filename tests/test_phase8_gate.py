"""Regression checks for the formal Phase 8 gate."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mesh_agent.physics.calculix import find_ccx
from mesh_agent.physics.static_gate import run

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "artifacts/phase8/v1"
try:
    CCX = find_ccx()
except FileNotFoundError:
    CCX = None


@unittest.skipIf(CCX is None, "CalculiX ccx executable is not installed")
class Phase8GateTests(unittest.TestCase):
    def test_gate_observes_real_timeout_and_warning_failures(self):
        with TemporaryDirectory() as directory:
            report = run(ARCHIVE, Path(directory) / "gate", executable=CCX)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["negative"]["timeout"]["error_type"], "TimeoutError")
        self.assertEqual(report["negative"]["solver_warning"]["error_type"], "ValueError")
        self.assertIn("solver warning/error", report["negative"]["solver_warning"]["error"])


if __name__ == "__main__":
    unittest.main()
