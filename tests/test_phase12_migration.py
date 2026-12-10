from pathlib import Path
import json
import tempfile
import unittest

from mesh_agent.physics.phase12_backend_probe import backend_available
from mesh_agent.physics.phase12_migration import classify_faces, evaluate_tier2
from mesh_agent.physics.static_milestone import expected_areas


def _record(center, area, normal, variation=0.0):
    return {"center_mm": center, "area_mm2": area,
            "normal_mean": normal, "normal_variation": variation}


class ClassifyFacesTests(unittest.TestCase):
    def test_plate_faces_classify_uniquely(self):
        expected = expected_areas(4.0)
        records = [
            _record([0.0, 12.0, 3.0], expected["fixed_end"], [-1.0, 0.0, 0.0]),
            _record([40.0, 12.0, 3.0], expected["load_end"], [1.0, 0.0, 0.0]),
            _record([20.0, 0.0, 3.0], expected["y_min"], [0.0, -1.0, 0.0]),
            _record([20.0, 24.0, 3.0], expected["y_max"], [0.0, 1.0, 0.0]),
            _record([20.0, 12.0, 0.0], expected["z_min"], [0.0, 0.0, -1.0]),
            _record([20.0, 12.0, 6.0], expected["z_max"], [0.0, 0.0, 1.0]),
            _record([20.0, 12.0, 3.0], expected["bore"], [0.0, 0.0, 1.0], variation=1.2),
        ]
        mapping, errors = classify_faces(records, expected)
        self.assertEqual(errors, [])
        self.assertEqual(set(mapping), set(expected))

    def test_ambiguity_is_an_error(self):
        expected = expected_areas(4.0)
        records = [
            _record([0.0, 12.0, 3.0], expected["fixed_end"], [-1.0, 0.0, 0.0]),
            _record([0.0, 12.0, 3.0], expected["fixed_end"], [-1.0, 0.0, 0.0]),
        ]
        mapping, errors = classify_faces(records, expected)
        self.assertTrue(errors)
        self.assertNotIn("fixed_end", mapping)


class Tier2GateTests(unittest.TestCase):
    def test_evaluate_tier2(self):
        gmsh = {"end_mean_ux_mm": 0.00214, "annulus_mean_sigma_xx_mpa": 11.99}
        close = {"end_mean_ux_mm": 0.00215, "annulus_mean_sigma_xx_mpa": 11.8}
        self.assertTrue(evaluate_tier2(close, gmsh)["passed"])
        far = {"end_mean_ux_mm": 0.00214, "annulus_mean_sigma_xx_mpa": 13.5}
        self.assertFalse(evaluate_tier2(far, gmsh)["passed"])


@unittest.skipUnless(backend_available(), "real netgen-mesher not available in this venv")
class MigrationSmokeTests(unittest.TestCase):
    def test_tier1_binding_transfer(self):
        from mesh_agent.physics.phase12_migration import _face_records
        from netgen.occ import OCCGeometry

        root = Path(__file__).resolve().parents[1]
        step = root / "artifacts" / "phase11" / "v1" / "plate-r4" / "geometry.step"
        records = _face_records(OCCGeometry(str(step)))
        mapping, errors = classify_faces(records, expected_areas(4.0))
        self.assertEqual(errors, [])
        self.assertEqual(set(mapping), set(expected_areas(4.0)))


if __name__ == "__main__":
    unittest.main()
