import unittest

from mesh_agent.physics.phase12_wp2_netgen import classify_plate_faces
from mesh_agent.physics.phase13_design import Design, expected_areas


def _record(center, area, variation=0.0):
    return {"center_mm": center, "area_mm2": area,
            "normal_mean": [0.0, 0.0, 1.0], "normal_variation": variation}


class ClassifyPlateFacesTests(unittest.TestCase):
    def test_variable_thickness_classification(self):
        design = Design(4.5, 5.5)
        expected = expected_areas(design)
        records = [
            _record([0.0, 12.0, 2.75], expected["fixed_end"]),
            _record([40.0, 12.0, 2.75], expected["load_end"]),
            _record([20.0, 0.0, 2.75], expected["y_min"]),
            _record([20.0, 24.0, 2.75], expected["y_max"]),
            _record([20.0, 12.0, 0.0], expected["z_min"]),
            _record([20.0, 12.0, 5.5], expected["z_max"]),
            _record([20.0, 12.0, 2.75], expected["bore"], variation=1.1),
        ]
        # fix normals for planar faces (dominant axis encoding)
        normals = {
            0: [-1.0, 0.0, 0.0], 1: [1.0, 0.0, 0.0], 2: [0.0, -1.0, 0.0],
            3: [0.0, 1.0, 0.0], 4: [0.0, 0.0, -1.0], 5: [0.0, 0.0, 1.0],
        }
        for index, normal in normals.items():
            records[index]["normal_mean"] = normal
        mapping, errors = classify_plate_faces(records, design)
        self.assertEqual(errors, [])
        self.assertEqual(set(mapping), set(expected))


if __name__ == "__main__":
    unittest.main()
