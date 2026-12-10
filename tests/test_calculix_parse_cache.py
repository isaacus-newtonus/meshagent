import tempfile
import unittest
from pathlib import Path

import numpy as np

from mesh_agent.physics.calculix import _parse_dat_uncached, parse_dat


class ParseDatCacheTests(unittest.TestCase):
    def test_cached_parse_matches_uncached_and_invalidates_on_rewrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "job.dat"
            content = (
                "displacements (vx,vy,vz) for set NALL\n"
                "1 0.001 0.0 0.0\n2 0.002 0.0 0.0\n\n"
                "forces (fx,fy,fz) for set NALL\n"
                "1 0.0 0.0 -10.0\n2 0.0 0.0 -10.0\n\n"
                "stresses (elem, integ.pt., fx,fy,fz,sxy,sxz,syz) for set EALL\n"
                "1 1 5.0 0.0 0.0 0.0 0.0 0.0\n"
                "2 1 5.0 0.0 0.0 0.0 0.0 0.0\n"
            )
            path.write_text(content, encoding="utf-8")
            first = parse_dat(path)
            second = parse_dat(path)
            self.assertIs(first, second)
            reference = _parse_dat_uncached(path)
            for section in ("displacements", "forces", "stresses"):
                self.assertEqual(set(first[section]), set(reference[section]))
            np.testing.assert_array_equal(
                first["displacements"][1], reference["displacements"][1]
            )
            # Rewrite with different size -> cache must invalidate.
            path.write_text(content + "\n", encoding="utf-8")
            third = parse_dat(path)
            self.assertIsNot(third, first)


if __name__ == "__main__":
    unittest.main()
