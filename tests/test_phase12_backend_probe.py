from pathlib import Path
import tempfile
import unittest

import numpy as np

from mesh_agent.physics.phase12_backend_probe import (
    backend_available,
    classify_face_center,
    tet_determinants,
    triangle_areas,
)


class ProbeHelperTests(unittest.TestCase):
    def test_classify_face_center_regions(self):
        self.assertEqual(classify_face_center((0.0, 12.0, 3.0)), "fixed_end")
        self.assertEqual(classify_face_center((40.0, 12.0, 3.0)), "load_end")
        self.assertEqual(classify_face_center((20.0, 0.0, 3.0)), "y_min")
        self.assertEqual(classify_face_center((20.0, 24.0, 3.0)), "y_max")
        self.assertEqual(classify_face_center((20.0, 12.0, 0.0)), "z_min")
        self.assertEqual(classify_face_center((20.0, 12.0, 6.0)), "z_max")
        self.assertEqual(classify_face_center((20.0, 12.0, 3.0)), "bore")

    def test_tet_determinants_and_triangle_areas(self):
        points = np.array([
            [0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0],
            [1.0, 1.0, 0.0],
        ])
        dets = tet_determinants(points, np.array([[0, 1, 2, 3]]))
        self.assertAlmostEqual(float(dets[0]), 1.0)
        areas = triangle_areas(points, np.array([[0, 1, 2]]))
        self.assertAlmostEqual(float(areas[0]), 0.5)


@unittest.skipUnless(backend_available(), "real netgen-mesher not available in this venv")
class BackendProbeSmokeTests(unittest.TestCase):
    def test_probe_runs_on_frozen_case(self):
        from mesh_agent.physics.phase12_backend_probe import run_probe

        root = Path(__file__).resolve().parents[1]
        step = root / "artifacts" / "phase11" / "v1" / "plate-r4" / "geometry.step"
        with tempfile.TemporaryDirectory() as directory:
            report = run_probe(step, Path(directory), maxh=5.0)
        self.assertIn("P1_step_import", report["steps"])


if __name__ == "__main__":
    unittest.main()
