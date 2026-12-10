from pathlib import Path
import unittest

import numpy as np

from mesh_agent.physics.phase12_backend_probe import backend_available
from mesh_agent.physics.phase12_remaining import (
    classify_ftc_faces,
    near_far_edge_ratio,
    screening_agreement,
)


def _synthetic_grid():
    # Two tets near the hole axis region and far ones, via explicit points.
    points = []
    offset = 0.0
    for index in range(4):
        cx, cy = (4.5 + index, 12.0) if index < 2 else (30.0 + index, 12.0)
        base = len(points)
        points += [
            [cx - 0.5, cy - 0.5, 0.0], [cx + 0.5, cy - 0.5, 0.0],
            [cx, cy + 0.5, 0.0], [cx, cy, 1.0],
        ]
        offset = base
    points = np.array(points, dtype=float)
    tets = np.array([[4 * i, 4 * i + 1, 4 * i + 2, 4 * i + 3] for i in range(4)])
    return points, tets


class RemainingHelperTests(unittest.TestCase):
    def test_near_far_ratio_finite(self):
        points, tets = _synthetic_grid()
        stats = near_far_edge_ratio(points, tets, center_xy=(0.0, 12.0),
                                    radius=4.0, band=2.0, far_radius=16.0)
        self.assertGreater(stats["ratio"], 0.0)
        self.assertEqual(stats["near_count"] + stats["far_count"], 4)

    def test_classify_ftc_faces(self):
        signatures = {
            "support": {"cad_area_mm2": 100.0, "center_mm": [0, 0, -1.5],
                        "bounding_box_mm": [-5, -5, -1.5, 5, 5, -1.5],
                        "geometry_kind": "plane_z"},
            "outer_torus": {"cad_area_mm2": 200.0, "center_mm": [0, 0, 1.0],
                            "bounding_box_mm": [-9, -9, 0, 9, 9, 2],
                            "geometry_kind": "torus"},
        }
        records = [
            {"center_mm": [0, 0, -1.5], "area_mm2": 100.0,
             "bounding_box": [-5, -5, -1.5, 5, 5, -1.5], "normal_variation": 0.0},
            {"center_mm": [0, 0, 1.0], "area_mm2": 200.0,
             "bounding_box": [-9, -9, 0, 9, 9, 2], "normal_variation": 1.4},
        ]
        mapping, errors = classify_ftc_faces(records, signatures)
        self.assertEqual(errors, [])
        self.assertEqual(mapping, {"support": 0, "outer_torus": 1})

    def test_screening_agreement(self):
        netgen = [{
            "status": "passed",
            "design": {"radius_mm": 4.0, "thickness_mm": 6.0},
            "targets": {"end_mean_ux_mm": 0.0022, "annulus_mean_sigma_xx_mpa": 11.0},
        }]
        gmsh = [{
            "status": "passed",
            "design": {"radius_mm": 4.0, "thickness_mm": 6.0},
            "raw_constraints_met": True,
            "level": {"targets": {"end_mean_ux_mm": 0.0022,
                                  "annulus_mean_sigma_xx_mpa": 11.0}},
        }]
        result = screening_agreement(netgen, gmsh)
        self.assertEqual(result["compared"], 1)
        self.assertEqual(result["agreements"], 1)
        self.assertAlmostEqual(result["median_relative_diff"]["end_mean_ux_mm"], 0.0)


@unittest.skipUnless(backend_available(), "real netgen-mesher not available in this venv")
class RemainingSmokeTests(unittest.TestCase):
    def test_ftc_import_and_classify(self):
        from netgen.occ import OCCGeometry

        from mesh_agent.physics.phase12_migration import _face_records
        from mesh_agent.physics.phase12_remaining import _face_bbox, classify_ftc_faces

        root = Path(__file__).resolve().parents[1]
        step = root / "examples" / "external" / "nist" / "nist_ftc_11_asme1_rb.stp"
        import json as _json
        signatures = _json.loads(
            (root / "artifacts/phase12/external-nist-ftc11-v1/cad-binding.json")
            .read_text(encoding="utf-8"))["regions"]
        geo = OCCGeometry(str(step))
        records = _face_records(geo)
        for record, face in zip(records, geo.faces):
            record["bounding_box"] = _face_bbox(face)
        mapping, errors = classify_ftc_faces(records, signatures)
        self.assertEqual(errors, [])
        self.assertEqual(set(mapping), set(signatures))


if __name__ == "__main__":
    unittest.main()
