import unittest

from mesh_agent.physics.phase12_backend_probe import backend_available
from mesh_agent.physics.phase12_ftc06 import classify_support_load, load_signatures


class Ftc06SignatureTests(unittest.TestCase):
    def test_signatures_loaded_from_frozen_config(self):
        import json
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        config = json.loads(
            (root / "configs" / "phase12_remaining2.json").read_text(encoding="utf-8"))
        signatures = load_signatures(config)
        self.assertEqual(set(signatures), {"support", "load"})
        self.assertAlmostEqual(signatures["support"]["cad_area_mm2"], 71263.689, places=2)

    def test_classify_support_load(self):
        signatures = {
            "support": {"cad_area_mm2": 100.0, "center_mm": [0, 0, -5],
                        "bounding_box_mm": [-5, 0, -10, 5, 0, 0],
                        "geometry_kind": "plane_z"},
            "load": {"cad_area_mm2": 50.0, "center_mm": [0, 2, 0],
                     "bounding_box_mm": [-5, 0, 0, 5, 4, 0],
                     "geometry_kind": "plane_z"},
        }
        records = [
            {"center_mm": [0, 0, -5], "area_mm2": 100.0,
             "bounding_box": [-5, 0, -10, 5, 0, 0], "normal_variation": 0.0},
            {"center_mm": [0, 2, 0], "area_mm2": 50.0,
             "bounding_box": [-5, 0, 0, 5, 4, 0], "normal_variation": 0.0},
            {"center_mm": [9, 9, 9], "area_mm2": 10.0,
             "bounding_box": [8, 8, 8, 10, 10, 10], "normal_variation": 1.0},
        ]
        mapping = classify_support_load(records, signatures)
        self.assertEqual(mapping, {"support": 0, "load": 1})


@unittest.skipUnless(backend_available(), "real netgen-mesher not available in this venv")
class Ftc06NetgenSmokeTests(unittest.TestCase):
    def test_netgen_imports_and_classifies(self):
        from netgen.occ import OCCGeometry

        from mesh_agent.physics.phase12_ftc06 import STEP_PATH, _face_bbox
        from mesh_agent.physics.phase12_migration import _face_records
        import json
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        config = json.loads(
            (root / "configs" / "phase12_remaining2.json").read_text(encoding="utf-8"))
        signatures = load_signatures(config)
        geo = OCCGeometry(str(STEP_PATH))
        records = _face_records(geo)
        for record, face in zip(records, geo.faces):
            record["bounding_box"] = _face_bbox(face)
        mapping = classify_support_load(records, signatures)
        self.assertEqual(set(mapping), {"support", "load"})


if __name__ == "__main__":
    unittest.main()
