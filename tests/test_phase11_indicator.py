"""Regression checks for Phase 11 WP2 stress-recovery indicators."""

import unittest

import numpy as np

from mesh_agent.physics.phase11_indicator import (
    element_stress_tensor, stress_recovery_indicator,
)


class StressRecoveryIndicatorTests(unittest.TestCase):
    def test_constant_stress_has_zero_indicator(self):
        points = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0],
                           [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
        tetrahedra = np.array([[0, 1, 2, 3]])
        stress = np.full((1, 6), 3.0)
        indicators, summary = stress_recovery_indicator(
            points, tetrahedra, np.array([1.0]), stress,
        )
        self.assertEqual(float(indicators[0]), 0.0)
        self.assertEqual(summary["global_indicator"], 0.0)
        self.assertEqual(summary["relative_indicator"], 0.0)
        self.assertEqual(summary["marked_fraction_top_30pct"], 0.0)

    def test_discontinuous_stress_produces_positive_indicator(self):
        points = np.array([
            [0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
            [0.0, 0.0, 1.0], [0.0, 0.0, -1.0],
        ])
        tetrahedra = np.array([[0, 1, 2, 3], [0, 1, 2, 4]])
        vertices = points[tetrahedra]
        determinant = np.abs(np.linalg.det(
            (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1),
        ))
        stress = np.array([[1.0] * 6, [3.0] * 6])
        indicators, summary = stress_recovery_indicator(
            points, tetrahedra, determinant, stress,
        )
        self.assertTrue(np.all(indicators > 0))
        self.assertGreater(summary["global_indicator"], 0.0)
        self.assertGreater(summary["relative_indicator"], 0.0)
        self.assertAlmostEqual(summary["marked_fraction_top_30pct"], 0.5)

    def test_invalid_determinant_is_rejected(self):
        points = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0],
                           [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
        with self.assertRaisesRegex(ValueError, "positive finite"):
            stress_recovery_indicator(
                points, np.array([[0, 1, 2, 3]]), np.array([0.0]), np.ones((1, 6)),
            )

    def test_stress_table_must_cover_every_element(self):
        with self.assertRaisesRegex(ValueError, "does not cover every tetrahedron"):
            element_stress_tensor({1: [np.ones(6)]}, np.array([[0, 1, 2, 3], [0, 1, 2, 3]]))


if __name__ == "__main__":
    unittest.main()
