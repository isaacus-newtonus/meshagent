import json
import unittest
from pathlib import Path

from mesh_agent.physics.phase12_backend_probe import backend_available
from mesh_agent.physics.phase12_ftc10 import load_signatures

ROOT = Path(__file__).resolve().parents[1]


class Ftc10ConfigTests(unittest.TestCase):
    def test_signatures_present(self):
        config = json.loads(
            (ROOT / "configs" / "phase12_ftc10.json").read_text(encoding="utf-8"))
        signatures = load_signatures(config)
        self.assertEqual(set(signatures), {"support", "load"})
        self.assertAlmostEqual(signatures["support"]["cad_area_mm2"], 6965.006, places=2)
        self.assertAlmostEqual(signatures["load"]["cad_area_mm2"], 2482.157, places=2)

    def test_provenance_hash_matches_case_file(self):
        import hashlib

        provenance = json.loads(
            (ROOT / "examples" / "external" / "nist" / "provenance-ftc10.json")
            .read_text(encoding="utf-8"))
        step = ROOT / "examples" / "external" / "nist" / "nist_ftc_10_asme1_rb.stp"
        self.assertEqual(
            provenance["file_sha256"], hashlib.sha256(step.read_bytes()).hexdigest()
        )


@unittest.skipUnless(backend_available(), "real netgen-mesher not available in this venv")
class Ftc10NetgenSmokeTests(unittest.TestCase):
    def test_import_and_classify(self):
        from netgen.occ import OCCGeometry

        from mesh_agent.physics.phase12_ftc10 import STEP_PATH, _classifications

        config = json.loads(
            (ROOT / "configs" / "phase12_ftc10.json").read_text(encoding="utf-8"))
        signatures = load_signatures(config)
        mapping, region_by_index, face_count = _classifications(signatures)
        self.assertEqual(face_count, 214)
        self.assertEqual(set(mapping), {"support", "load"})
        self.assertEqual(region_by_index[mapping["support"]], "support")


if __name__ == "__main__":
    unittest.main()
