"""Regression checks for Phase 11 WP4 combined indicators and experiments."""

import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from mesh_agent.physics.phase11_indicator import (
    combined_stress_residual_indicator, traction_jump_indicator,
)
from mesh_agent.physics.phase11_wp4 import (
    SYMMETRIC_TOLERANCES, cost_statistics, evaluate_accuracy,
    generate_symmetric_uniform_mesh, paired_statistics, prepare_case,
    run_level, summarize_reference_records,
)
from mesh_agent.physics.symmetric_static import verify_mesh, world_mesh_to_local

ROOT = Path(__file__).resolve().parents[1]


class CombinedIndicatorTests(unittest.TestCase):
    def setUp(self):
        self.points = np.array([
            [0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0], [0.0, 0.0, -1.0],
        ])
        self.tetrahedra = np.array([[0, 1, 2, 3], [0, 1, 2, 4]])
        vertices = self.points[self.tetrahedra]
        self.determinant = np.abs(np.linalg.det(
            (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1),
        ))

    def test_constant_stress_has_zero_combined_indicator(self):
        indicator, summary = combined_stress_residual_indicator(
            self.points, self.tetrahedra, self.determinant, np.ones((2, 6)),
        )
        np.testing.assert_array_equal(indicator, np.zeros(2))
        self.assertEqual(summary["traction_jump"]["interior_face_count"], 1)
        self.assertEqual(summary["global_indicator"], 0.0)

    def test_stress_jump_produces_positive_residual_indicator(self):
        indicator, summary = combined_stress_residual_indicator(
            self.points, self.tetrahedra, self.determinant,
            np.array([[1.0] * 6, [3.0] * 6]),
        )
        self.assertTrue(np.all(indicator > 0))
        self.assertGreater(summary["traction_jump"]["global_indicator"], 0.0)
        self.assertEqual(summary["traction_jump"]["interior_face_count"], 1)

    def test_nonfinite_stress_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "nonfinite stress"):
            traction_jump_indicator(
                self.points, self.tetrahedra, np.array([[1.0] * 6, [np.nan] * 6]),
            )


class WP4StatisticsTests(unittest.TestCase):
    def test_cost_statistics(self):
        statistics = cost_statistics([1.0, 2.0, 3.0, None])
        self.assertEqual(statistics["count"], 3)
        self.assertEqual(statistics["mean"], 2.0)
        self.assertEqual(statistics["std"], 1.0)
        self.assertEqual(statistics["min"], 1.0)
        self.assertEqual(statistics["max"], 3.0)

    def test_paired_statistics(self):
        statistics = paired_statistics([(1.0, 1.5), (2.0, 2.2), (3.0, 3.1)])
        self.assertEqual(statistics["count"], 3)
        self.assertAlmostEqual(statistics["mean"], 0.26666666666666666)
        self.assertIsNotNone(statistics["ci95"])

    def test_reference_summary_and_uncertainty_rejection(self):
        records = [
            {"targets": {"value": 1.01}},
            {"targets": {"value": 1.005}},
            {"targets": {"value": 1.0}},
        ]
        summary = summarize_reference_records(records, {"value": 0.01})
        self.assertAlmostEqual(summary["value"]["reference_uncertainty"], 0.005)
        records[0]["targets"]["value"] = 1.03
        with self.assertRaisesRegex(ValueError, "Reference uncertainty"):
            summarize_reference_records(records, {"value": 0.01})


class WP4AccuracyTests(unittest.TestCase):
    def test_single_hole_accuracy_uses_annulus_diagnostic(self):
        record = {
            "targets": {"end_mean_ux_mm": 1.0, "annulus_mean_sigma_xx_mpa": 10.0},
            "integration": {
                "annulus": {
                    "stress_refinement_delta": 0.0001,
                    "gates": {
                        "volume_relative_error": True,
                        "volume_refinement_delta": True,
                        "stress_refinement_delta": True,
                    },
                },
            },
        }
        reference = {
            "end_mean_ux_mm": {"reference_value": 1.0, "reference_uncertainty": 0.001},
            "annulus_mean_sigma_xx_mpa": {
                "reference_value": 10.0, "reference_uncertainty": 0.005,
            },
        }
        accuracy = evaluate_accuracy("plate-r4", record, reference)
        self.assertTrue(accuracy["all_targets_met"])

    def test_symmetric_accuracy_checks_both_bores(self):
        diagnostic = {
            "stress_refinement_delta": 0.0001,
            "gates": {
                "volume_relative_error": True,
                "volume_refinement_delta": True,
                "stress_refinement_delta": True,
            },
        }
        record = {
            "targets": {
                "end_mean_ux_mm": 1.0,
                "left_annulus_sigma_xx_mpa": 10.0,
                "right_annulus_sigma_xx_mpa": 11.0,
            },
            "integration": {"left": diagnostic, "right": diagnostic},
        }
        reference = {
            "end_mean_ux_mm": {"reference_value": 1.0, "reference_uncertainty": 0.001},
            "left_annulus_sigma_xx_mpa": {
                "reference_value": 10.0, "reference_uncertainty": 0.005,
            },
            "right_annulus_sigma_xx_mpa": {
                "reference_value": 11.0, "reference_uncertainty": 0.005,
            },
        }
        accuracy = evaluate_accuracy("symmetric-r4", record, reference)
        self.assertTrue(accuracy["all_targets_met"])
        record["integration"]["left"] = {
            **diagnostic,
            "gates": {**diagnostic["gates"], "volume_relative_error": False},
        }
        self.assertFalse(evaluate_accuracy("symmetric-r4", record, reference)["all_targets_met"])


class WP4GeometryTests(unittest.TestCase):
    def test_symmetric_case_preparation_and_uniform_mesh(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            case_dir, step, template, cad_binding = prepare_case(
                "symmetric-r4", root, ROOT / "artifacts/phase11/v1/report.json",
            )
            self.assertTrue((case_dir / "design.json").is_file())
            self.assertTrue(cad_binding["coverage"]["complete"])
            world_mesh = case_dir / "world.msh"
            local_mesh = case_dir / "local.msh"
            generate_symmetric_uniform_mesh(step, world_mesh, cad_binding, 3.0)
            world_mesh_to_local(world_mesh, local_mesh, template.frame)
            _, binding, audit = verify_mesh(local_mesh, template)
            self.assertEqual(audit["status"], "passed")
            self.assertIn("bore_left", binding)
            self.assertIn("bore_right", binding)

    def test_failed_worker_is_retained(self):
        with TemporaryDirectory() as directory:
            case_dir = Path(directory)
            completed = CompletedProcess([], 1, stdout="", stderr="boom")
            with patch(
                "mesh_agent.physics.phase11_wp4.subprocess.run",
                return_value=completed,
            ):
                record = run_level(
                    "plate-r4", "geometric", "h1p8", 1, case_dir,
                    case_dir / "run", case_dir / "geometry.step",
                    None, None, "ccx", 1.8, 120,
                )
            self.assertEqual(record["status"], "failed")
            self.assertTrue((case_dir / "run" / "h1p8" / "failure.json").is_file())
            self.assertEqual(
                json.loads((case_dir / "run" / "h1p8" / "failure.json").read_text())["status"],
                "failed",
            )


if __name__ == "__main__":
    unittest.main()
