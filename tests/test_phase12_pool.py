import json
import unittest
from pathlib import Path

from mesh_agent.physics.phase12_pool import load_signatures

ROOT = Path(__file__).resolve().parents[1]


class PoolConfigTests(unittest.TestCase):
    def test_cases_and_signatures_frozen(self):
        config = json.loads(
            (ROOT / "configs" / "phase12_pool.json").read_text(encoding="utf-8"))
        self.assertEqual(set(config["cases"]), {"ftc07", "ftc08", "ftc09", "ctc01"})
        for case_cfg in config["cases"].values():
            step = ROOT / "examples" / "external" / "nist" / case_cfg["file"]
            self.assertTrue(step.is_file(), case_cfg["file"])
            signatures = load_signatures(case_cfg)
            self.assertEqual(set(signatures), {"support", "load"})
            self.assertGreater(signatures["support"]["cad_area_mm2"], 0)


if __name__ == "__main__":
    unittest.main()
