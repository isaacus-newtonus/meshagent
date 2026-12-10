import os
import subprocess
import sys
import unittest

import numpy as np

from mesh_agent.physics.phase11_indicator import (
    _traction_jump_indicator_reference,
    traction_jump_indicator,
)


def _two_tet_mesh():
    points = np.array([
        [0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0],
        [0.0, 0.0, 1.0], [1.0, 1.0, 1.0],
    ])
    tetrahedra = np.array([[0, 1, 2, 3], [1, 2, 3, 4]])
    stress = np.array([[10.0, 0, 0, 0, 0, 0], [4.0, 1.0, 0, 0.5, 0, 0]])
    return points, tetrahedra, stress


class VectorizedTractionTests(unittest.TestCase):
    def test_matches_reference_on_two_tets(self):
        points, tetrahedra, stress = _two_tet_mesh()
        reference, reference_summary = _traction_jump_indicator_reference(
            points, tetrahedra, stress
        )
        vectorized, vectorized_summary = traction_jump_indicator(
            points, tetrahedra, stress
        )
        np.testing.assert_allclose(vectorized, reference, rtol=1e-12, atol=1e-14)
        self.assertEqual(vectorized_summary["interior_face_count"], 1)
        self.assertEqual(
            vectorized_summary["interior_face_count"],
            reference_summary["interior_face_count"],
        )
        self.assertAlmostEqual(
            vectorized_summary["global_indicator"],
            reference_summary["global_indicator"],
            places=12,
        )

    def test_rejects_nonfinite_stress(self):
        points, tetrahedra, _ = _two_tet_mesh()
        with self.assertRaises(ValueError):
            traction_jump_indicator(
                points, tetrahedra, np.array([[np.nan] * 6, [0.0] * 6])
            )


class CapEnvTests(unittest.TestCase):
    def test_cap_env_override(self):
        env = dict(os.environ)
        env["PHASE11_WP4_H_MAX_MM"] = "1.25"
        completed = subprocess.run(
            [sys.executable, "-c",
             "from mesh_agent.physics.phase11_wp4 import WP4_H_MAX_MM; print(WP4_H_MAX_MM)"],
            capture_output=True, text=True, env=env, check=True,
        )
        self.assertAlmostEqual(float(completed.stdout.strip()), 1.25)


if __name__ == "__main__":
    unittest.main()
