"""Regression checks for Phase 11 WP2 baseline execution and summaries."""

import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import gmsh

from mesh_agent.physics.phase11_baseline import (
    evaluate_accuracy, generate_uniform_mesh, level_name, run_level,
    summarize_strategy,
)
from mesh_agent.physics.static_milestone import verified_mesh

ROOT = Path(__file__).resolve().parents[1]


class Phase11BaselineTests(unittest.TestCase):
    def setUp(self):
        self.reference_summary = {
            "end_mean_ux_mm": {"reference_value": 1.0, "reference_uncertainty": 0.001},
            "annulus_mean_sigma_xx_mpa": {
                "reference_value": 10.0, "reference_uncertainty": 0.005,
            },
        }

    def _record(self, level, size, ux, stress, cost, indicator=0.1, gates=True):
        return {
            "status": "passed", "level": level, "global_size_mm": size,
            "targets": {"end_mean_ux_mm": ux, "annulus_mean_sigma_xx_mpa": stress},
            "integration": {
                "stress_refinement_delta": 0.0001,
                "gates": {
                    "volume_relative_error": gates,
                    "volume_refinement_delta": gates,
                    "stress_refinement_delta": gates,
                },
            },
            "cost": {"subprocess_wall_time_s": cost},
            "indicator": {"relative_indicator": indicator},
        }

    def test_uniform_mesh_generator_preserves_semantic_groups(self):
        with TemporaryDirectory() as directory:
            mesh_path = Path(directory) / "uniform.msh"
            gmsh.initialize([], readConfigFiles=False)
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                gmsh.option.setNumber("Mesh.RandomSeed", 1)
                generate_uniform_mesh(
                    ROOT / "artifacts/phase11/v1/plate-r4/geometry.step",
                    mesh_path, 4.0, 3.0,
                )
                _, binding, audit = verified_mesh(mesh_path, 4.0)
            finally:
                gmsh.finalize()
            self.assertEqual(audit["status"], "passed")
            self.assertGreater(audit["metrics"]["tetrahedra"], 0)
            self.assertIn("bore", binding)
            self.assertIn("load_end", binding)

    def test_accuracy_requires_integration_gate(self):
        record = self._record("h0p75", 0.75, 1.0, 10.0, 1.0, gates=False)
        accuracy = evaluate_accuracy(record, self.reference_summary)
        self.assertTrue(accuracy["end_mean_ux_mm"]["accuracy_met"])
        self.assertFalse(accuracy["annulus_mean_sigma_xx_mpa"]["integration_gates_passed"])
        self.assertFalse(accuracy["annulus_mean_sigma_xx_mpa"]["accuracy_met"])
        self.assertFalse(accuracy["all_targets_met"])

    def test_strategy_summary_finds_first_passing_level(self):
        records = [
            self._record("h2p6", 2.6, 0.98, 9.5, 1.0, indicator=0.2),
            self._record("h1p8", 1.8, 0.995, 9.95, 2.0, indicator=0.1),
            self._record("h1p25", 1.25, 1.002, 10.02, 3.0, indicator=0.05),
        ]
        summary = summarize_strategy(records, self.reference_summary)
        self.assertEqual(summary["status"], "passed")
        self.assertEqual(summary["accuracy_status"], "passed")
        self.assertEqual(summary["first_passing_level"], "h1p8")
        self.assertEqual(summary["cost_to_pass_s"], 2.0)
        self.assertIn("h1p8", summary["pareto_levels"])

    def test_failed_worker_is_retained(self):
        with TemporaryDirectory() as directory:
            case_dir = Path(directory)
            completed = CompletedProcess([], 1, stdout="", stderr="boom")
            with patch(
                "mesh_agent.physics.phase11_baseline.subprocess.run",
                return_value=completed,
            ):
                record = run_level(
                    "plate-r4", "uniform", 2.6, case_dir,
                    case_dir / "geometry.step", "ccx", 300,
                )
            self.assertEqual(record["status"], "failed")
            self.assertIn("boom", record["error"])
            failure_path = case_dir / "uniform" / "h2p6" / "failure.json"
            self.assertTrue(failure_path.is_file())
            self.assertEqual(json.loads(failure_path.read_text())["status"], "failed")

    def test_level_name_is_stable(self):
        self.assertEqual(level_name(2.6), "h2p6")
        self.assertEqual(level_name(0.75), "h0p75")


if __name__ == "__main__":
    unittest.main()
