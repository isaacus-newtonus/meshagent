import hashlib
import json
from pathlib import Path

from mesh_agent.geometry3d import analyze_step


ROOT = Path(__file__).resolve().parents[1]
CASE_DIR = ROOT / "examples" / "external" / "nist"


def load_provenance():
    return json.loads((CASE_DIR / "provenance.json").read_text(encoding="utf-8"))


def test_nist_ftc11_file_is_frozen():
    provenance = load_provenance()
    path = CASE_DIR / provenance["file"]
    assert path.is_file()
    assert path.stat().st_size == provenance["file_bytes"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == provenance["file_sha256"]
    assert provenance["status"] == "smoke_test_passed"


def test_nist_ftc11_geometry_reference_is_reproducible():
    provenance = load_provenance()
    analysis = analyze_step(CASE_DIR / provenance["file"])
    expected = provenance["geometry_reference"]
    assert analysis["entity_counts"] == {
        "solids": expected["solid_count"],
        "surfaces": expected["surface_count"],
        "curves": expected["curve_count"],
        "points": expected["point_count"],
    }
    assert abs(analysis["solids"][0]["volume_mm3"] - expected["volume_mm3"]) < 1e-6
