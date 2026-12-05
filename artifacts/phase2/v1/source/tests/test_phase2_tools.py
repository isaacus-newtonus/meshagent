from pathlib import Path
import tempfile
import unittest

from mesh_agent.schemas import MeshConstraints
from mesh_agent.tools import build_default_registry
from mesh_agent.tools.base import ToolContext


class Phase2ToolTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-tools-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.events = []
        self.context = ToolContext(self.root, self.events.append)
        self.registry = build_default_registry()

    def test_registry_geometry_and_configuration(self):
        names = {item["name"] for item in self.registry.list_tools()}
        self.assertEqual(names, {
            "analyze_geometry", "detect_features", "set_global_size", "set_local_size",
            "set_mesh_algorithm", "generate_mesh", "evaluate_mesh", "locate_bad_elements", "export_mesh",
        })
        geometry = self.registry.invoke("analyze_geometry", {"case": "single-hole"}, self.context)
        self.assertEqual(geometry.status, "passed")
        self.assertAlmostEqual(geometry.data["geometry"]["analytic_area_mm2"], 960 - 16 * 3.141592653589793)
        features = self.registry.invoke("detect_features", {"case": "narrow-gap"}, self.context)
        self.assertEqual(features.status, "passed")
        self.assertAlmostEqual(features.data["features"]["narrow_gap_width_mm"], 0.8)
        constraints = MeshConstraints().to_dict()
        configured = self.registry.invoke("set_global_size", {"constraints": constraints, "global_size_mm": 3.0}, self.context)
        self.assertEqual(configured.status, "passed")
        self.assertEqual(configured.data["constraints"]["global_size_mm"], 3.0)

    def test_generate_evaluate_locate_and_export(self):
        constraints = MeshConstraints(max_triangles=2000).to_dict()
        generated = self.registry.invoke("generate_mesh", {
            "case": "single-hole", "refine": None, "constraints": constraints, "output_dir": "work/c1",
        }, self.context)
        self.assertEqual(generated.status, "passed", generated.to_dict())
        candidate = generated.data["candidate"]
        evaluated = self.registry.invoke("evaluate_mesh", {
            "mesh_path": candidate, "case": "single-hole", "refine": None, "constraints": constraints,
        }, self.context)
        self.assertEqual(evaluated.status, "passed", evaluated.to_dict())
        located = self.registry.invoke("locate_bad_elements", {
            "mesh_path": candidate, "case": "single-hole", "quality_threshold": 0.20,
        }, self.context)
        self.assertEqual(located.status, "passed")
        exported = self.registry.invoke("export_mesh", {
            "mesh_path": candidate, "output_path": "published/mesh.msh",
        }, self.context)
        self.assertEqual(exported.status, "passed")
        self.assertTrue((self.root / "published/mesh.msh").is_file())
        duplicate = self.registry.invoke("export_mesh", {"mesh_path": candidate, "output_path": "published/mesh.msh"}, self.context)
        self.assertEqual(duplicate.status, "failed")
        self.assertEqual(duplicate.error.code, "validation_error")

    def test_invalid_inputs_and_timeout_do_not_publish(self):
        invalid = self.registry.invoke("analyze_geometry", {"case": "unknown"}, self.context)
        self.assertEqual(invalid.status, "failed")
        self.assertEqual(invalid.error.code, "validation_error")
        constraints = MeshConstraints(timeout_s=0.001).to_dict()
        timed_out = self.registry.invoke("generate_mesh", {
            "case": "rectangle", "refine": None, "constraints": constraints, "output_dir": "work/timeout",
        }, self.context)
        self.assertEqual(timed_out.status, "failed")
        self.assertFalse((self.root / "work/timeout/candidate.msh").exists())

    def test_evaluation_enforces_extra_hard_constraints(self):
        constraints = MeshConstraints(max_triangles=1).to_dict()
        generated = self.registry.invoke("generate_mesh", {
            "case": "rectangle", "refine": None, "constraints": constraints, "output_dir": "work/rect",
        }, self.context)
        self.assertEqual(generated.status, "passed", generated.to_dict())
        evaluated = self.registry.invoke("evaluate_mesh", {
            "mesh_path": generated.data["candidate"], "case": "rectangle", "refine": None, "constraints": constraints,
        }, self.context)
        self.assertEqual(evaluated.status, "failed")
        self.assertTrue(any("Triangle count" in failure for failure in evaluated.data["report"]["failures"]))


if __name__ == "__main__":
    unittest.main()
