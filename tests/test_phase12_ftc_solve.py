import tempfile
import unittest
from pathlib import Path

import numpy as np

from mesh_agent.physics.phase12_backend_probe import backend_available, tet_determinants
from mesh_agent.physics.phase12_ftc_solve import _meshio_data


class MeshioDataTests(unittest.TestCase):
    def test_orientation_flip_for_negative_determinants(self):
        points = np.array([
            [0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0],
        ])
        # Node order with negative determinant (swap y/z axes orientation).
        tets = np.array([[0, 2, 1, 3]])
        self.assertLess(float(tet_determinants(points, tets)[0]), 0.0)
        tris = np.array([[0, 1, 2]])
        data, flipped = _meshio_data(
            points, tets, tris, np.array([1]), {1: "load"}
        )
        self.assertTrue(flipped)
        dets = tet_determinants(data.points, data.cells_dict["tetra"])
        self.assertGreater(float(dets[0]), 0.0)
        self.assertEqual(
            int(data.field_data["load"][0]),
            int(data.cell_data_dict["gmsh:physical"]["triangle"][0]),
        )


@unittest.skipUnless(backend_available(), "real netgen-mesher not available in this venv")
class FtcSolveSmokeTests(unittest.TestCase):
    def test_full_chain(self):
        from mesh_agent.physics.phase12_ftc_solve import run_assessment

        with tempfile.TemporaryDirectory() as directory:
            report = run_assessment(Path(directory) / "out")
        self.assertEqual(set(report["gates"]), {"S1_mesh_determinism", "S2_scikit_targets", "S3_calculix_chain"})


if __name__ == "__main__":
    unittest.main()
