import json
from pathlib import Path
import re
import tempfile
import unittest

import meshio
import numpy as np

from mesh_agent.viewer import write_preview


class MeshViewTests(unittest.TestCase):
    def test_preview_preserves_planar_tags_and_extracts_tetra_exterior(self):
        with tempfile.TemporaryDirectory(prefix="meshagent-view-") as directory:
            root = Path(directory)
            planar = root / "planar.msh"
            volume = root / "volume.msh"
            preview = root / "preview.html"
            points = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1.], [0., 0., -1.]])
            unsafe_label = "</script><test>"
            meshio.write(planar, meshio.Mesh(
                points[:3], [("triangle", [[0, 1, 2]]), ("line", [[0, 1]])],
                cell_data={"gmsh:physical": [[1], [2]], "gmsh:geometrical": [[1], [1]]},
                field_data={"domain": [1, 2], unsafe_label: [2, 1]},
            ), file_format="gmsh22")
            meshio.write(volume, meshio.Mesh(
                points, [("tetra", [[0, 1, 2, 3], [0, 2, 1, 4]]), ("triangle", [[0, 1, 3]])],
                cell_data={"gmsh:physical": [[1, 1], [2]], "gmsh:geometrical": [[1, 1], [1]]},
                field_data={"solid": [1, 3], "refined_boundary": [2, 2]},
            ), file_format="gmsh22")

            write_preview([planar, volume], preview)
            html = preview.read_text()
            payload, = re.findall(r'<script id="mesh-data" type="application/json">(.*?)</script>', html)
            flat, tetra = json.loads(payload)
            self.assertIs(flat["planar"], True)
            self.assertEqual(flat["borders"], [{"name": unsafe_label, "indices": [0, 1]}])
            self.assertNotIn(unsafe_label, html)
            self.assertIs(tetra["planar"], False)
            self.assertEqual(tetra["triangles"], 6)
            self.assertEqual(tetra["tetrahedra"], 2)
            self.assertEqual({group["name"]: len(group["indices"]) // 3 for group in tetra["faces"]},
                             {"refined_boundary": 1, "solid": 5})

            with self.assertRaises(FileExistsError):
                write_preview([planar], preview)
            self.assertEqual(preview.read_text(), html)


if __name__ == "__main__":
    unittest.main()
