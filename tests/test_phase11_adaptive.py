"""Regression checks for Phase 11 WP3 adaptive remeshing."""

import json
from pathlib import Path
import re
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import gmsh
import numpy as np

from mesh_agent.physics.phase11_adaptive import (
    H_MAX_MM, determine_stop, generate_adaptive_mesh, load_size_field,
    run_round, score_record, size_field_from_indicator, write_size_field,
)
from mesh_agent.physics.static_milestone import verified_mesh

ROOT = Path(__file__).resolve().parents[1]


class AdaptiveSizeFieldTests(unittest.TestCase):
    def test_indicator_maps_to_bounded_size_field(self):
        points = np.array([
            [0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0], [1.0, 1.0, 1.0],
        ])
        tetrahedra = np.array([[0, 1, 2, 3], [1, 2, 3, 4]])
        centers, sizes, summary = size_field_from_indicator(
            points, tetrahedra, np.array([1.0, 4.0]),
        )
        self.assertEqual(centers.shape, (2, 3))
        self.assertTrue(np.all((sizes >= 0.55) & (sizes <= H_MAX_MM)))
        self.assertGreater(sizes[0], sizes[1])
        self.assertEqual(summary["point_count"], 2)
        self.assertAlmostEqual(summary["refined_fraction"], 0.5)

    def test_zero_indicator_uses_maximum_size(self):
        points = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0],
                           [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
        _, sizes, _ = size_field_from_indicator(
            points, np.array([[0, 1, 2, 3]]), np.array([0.0]),
        )
        self.assertEqual(float(sizes[0]), H_MAX_MM)

    def test_invalid_indicator_is_rejected(self):
        points = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0],
                           [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
        for indicator in (np.array([-1.0]), np.array([np.nan])):
            with self.subTest(indicator=indicator):
                with self.assertRaisesRegex(ValueError, "finite nonnegative"):
                    size_field_from_indicator(points, np.array([[0, 1, 2, 3]]), indicator)

    def test_size_field_round_trip_and_range_validation(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "size-field.json"
            centers = np.array([[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]])
            write_size_field(path, centers, np.array([0.8, 1.2]))
            loaded_centers, loaded_sizes = load_size_field(path)
            np.testing.assert_array_equal(loaded_centers, centers)
            np.testing.assert_array_equal(loaded_sizes, np.array([0.8, 1.2]))
            write_size_field(path, centers, np.array([0.1, 1.2]))
            with self.assertRaisesRegex(ValueError, "outside the frozen range"):
                load_size_field(path)

    def test_adaptive_mesh_preserves_and_rebinds_semantic_groups(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            field = root / "size-field.json"
            centers = np.array([
                [0.0, 0.0, 0.0], [40.0, 0.0, 0.0], [0.0, 24.0, 0.0],
                [0.0, 0.0, 6.0], [40.0, 24.0, 6.0], [20.0, 12.0, 3.0],
            ])
            write_size_field(field, centers, np.full(len(centers), 1.2))
            mesh_path = root / "adaptive.msh"
            gmsh.initialize([], readConfigFiles=False)
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                gmsh.option.setNumber("Mesh.RandomSeed", 1)
                generate_adaptive_mesh(
                    ROOT / "artifacts/phase11/v1/plate-r4/geometry.step",
                    mesh_path, 4.0, 1.8, field,
                )
            finally:
                gmsh.finalize()
            _, binding, audit = verified_mesh(mesh_path, 4.0)
            self.assertEqual(audit["status"], "passed")
            self.assertIn("bore", binding)
            self.assertIn("load_end", binding)

            swapped = root / "swapped.msh"
            names = {b'"fixed_end"': b'"load_end"', b'"load_end"': b'"fixed_end"'}
            payload, count = re.subn(
                rb'"(?:fixed_end|load_end)"', lambda match: names[match[0]],
                mesh_path.read_bytes(),
            )
            self.assertEqual(count, 2)
            swapped.write_bytes(payload)
            with self.assertRaisesRegex(ValueError, "Mesh group on the wrong geometry"):
                verified_mesh(swapped, 4.0)


class AdaptiveStopTests(unittest.TestCase):
    def _record(self, level, score, met=False):
        return {
            "status": "passed", "level": level, "score": score,
            "accuracy": {"all_targets_met": met},
        }

    def test_accuracy_met_has_priority(self):
        self.assertEqual(
            determine_stop([self._record("L0", 1.0, met=True)], 0.0),
            "accuracy_met",
        )

    def test_level_budget_exhaustion(self):
        self.assertEqual(
            determine_stop([self._record("L0", 1.0)], 0.0, max_levels=1),
            "level_budget_exhausted",
        )

    def test_wall_budget_exhaustion(self):
        self.assertEqual(
            determine_stop([self._record("L0", 1.0)], 180.0),
            "wall_budget_exhausted",
        )

    def test_stagnation_after_two_small_improvements(self):
        records = [
            self._record("L0", 2.0), self._record("L1", 1.99),
            self._record("L2", 1.98),
        ]
        self.assertEqual(determine_stop(records, 0.0), "stagnation")

    def test_meaningful_improvement_does_not_stagnate(self):
        records = [
            self._record("L0", 2.0), self._record("L1", 1.5),
            self._record("L2", 1.4),
        ]
        self.assertIsNone(determine_stop(records, 0.0))

    def test_integration_failure_has_no_score(self):
        record = {
            "targets": {"end_mean_ux_mm": 1.0, "annulus_mean_sigma_xx_mpa": 10.0},
            "integration": {
                "stress_refinement_delta": 0.1,
                "gates": {
                    "volume_relative_error": False,
                    "volume_refinement_delta": False,
                    "stress_refinement_delta": False,
                },
            },
        }
        reference = {
            "end_mean_ux_mm": {"reference_value": 1.0, "reference_uncertainty": 0.001},
            "annulus_mean_sigma_xx_mpa": {
                "reference_value": 10.0, "reference_uncertainty": 0.005,
            },
        }
        _, score = score_record(record, reference)
        self.assertIsNone(score)

    def test_failed_worker_is_retained(self):
        with TemporaryDirectory() as directory:
            case_dir = Path(directory)
            completed = CompletedProcess([], 1, stdout="", stderr="boom")
            with patch(
                "mesh_agent.physics.phase11_adaptive.subprocess.run",
                return_value=completed,
            ):
                record = run_round(
                    "plate-r4", "L0", case_dir, case_dir / "geometry.step", "ccx",
                )
            self.assertEqual(record["status"], "failed")
            self.assertTrue((case_dir / "L0" / "failure.json").is_file())
            self.assertEqual(
                json.loads((case_dir / "L0" / "failure.json").read_text())["status"],
                "failed",
            )


if __name__ == "__main__":
    unittest.main()
