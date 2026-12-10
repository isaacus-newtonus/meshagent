import unittest

import numpy as np

from mesh_agent.physics.phase12_graded_profile import radial_profile


class RadialProfileTests(unittest.TestCase):
    def test_profile_binning(self):
        # Two unit tets: one near hole axis (center 20,12), one far.
        def tet(cx, cy, scale):
            return [
                [cx, cy, 0.0], [cx + scale, cy, 0.0],
                [cx, cy + scale, 0.0], [cx, cy, scale],
            ]
        points = np.array(tet(24.5, 12.0, 1.0) + tet(40.0, 12.0, 2.0))
        tets = np.array([[0, 1, 2, 3], [4, 5, 6, 7]])
        profile = radial_profile(points, tets)
        self.assertEqual(len(profile), 9)
        near = [b for b in profile if b["count"]][0]
        far = [b for b in profile if b["count"]][-1]
        self.assertLess(near["median_edge_mm"], far["median_edge_mm"])


if __name__ == "__main__":
    unittest.main()
