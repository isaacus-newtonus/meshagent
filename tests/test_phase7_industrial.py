from pathlib import Path
import tempfile
import unittest

import gmsh

from mesh_agent.backends import GmshBackend, MeshRequest, StructuredBoxBackend
from mesh_agent.geometry3d import analyze_step, repair_step
from mesh_agent.industrial import IndustrialCase, IndustrialRunner
from mesh_agent.step_mesher import create_demo_step


class Phase7IndustrialTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-industrial-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.step = self.root / "plate.step"
        gmsh.initialize([], readConfigFiles=False)
        try:
            create_demo_step(self.step)
        finally:
            gmsh.finalize()

    def test_step_analysis_and_conservative_repair(self):
        analysis = analyze_step(self.step)
        self.assertEqual(analysis["entity_counts"]["solids"], 1)
        self.assertTrue(analysis["features"]["hole_candidates"])
        self.assertTrue(analysis["surface_adjacency"])
        repaired = self.root / "repaired.step"
        report = repair_step(self.step, repaired)
        self.assertEqual(report["input_sha256"], analysis["sha256"])
        self.assertNotEqual(report["output_sha256"], analysis["sha256"])
        self.assertLess(report["volume_relative_error"], 1e-8)
        self.assertLess(report["area_relative_error"], 1e-8)

    def test_backend_capabilities_reject_unsupported_requests(self):
        step_request = MeshRequest("step", self.root / "gmsh.msh", geometry_path=self.step,
                                   refined_surface_tags=(7,), global_size_mm=4.0, local_size_mm=1.0)
        self.assertTrue(GmshBackend().supports(step_request))
        self.assertFalse(StructuredBoxBackend().supports(step_request))
        box_request = MeshRequest("box", self.root / "box.msh", box_dimensions=(4, 4, 4),
                                  global_size_mm=2.0, local_size_mm=1.0)
        self.assertTrue(StructuredBoxBackend().supports(box_request))

    def test_structured_box_mesh_passes_independent_audit(self):
        request = MeshRequest("box", self.root / "box.msh", box_dimensions=(6, 4, 2),
                              global_size_mm=2.0, local_size_mm=1.0)
        result = StructuredBoxBackend().mesh(request)
        self.assertEqual(result.status, "passed", result.to_dict())
        self.assertEqual(result.metrics["nonpositive_or_nonfinite_jacobians"], 0)
        self.assertEqual(result.metrics["missing_boundary_faces"], 0)
        self.assertGreater(result.metrics["tetrahedra"], 0)

    def test_gmsh_backend_generates_step_mesh(self):
        request = MeshRequest("step", self.root / "gmsh.msh", geometry_path=self.step,
                              refined_surface_tags=(7,), global_size_mm=4.0, local_size_mm=1.0)
        result = GmshBackend().mesh(request)
        self.assertEqual(result.status, "passed", result.to_dict())
        self.assertEqual(result.metrics["nonpositive_or_nonfinite_jacobians"], 0)
        self.assertEqual(result.metrics["missing_boundary_faces"], 0)

    def test_industrial_runner_records_expected_rejection(self):
        runner = IndustrialRunner()
        case = IndustrialCase("reject-step", "step", "structured-box",
                              geometry_path=self.step, refined_surface_tags=(7,), expected_success=False)
        result = runner.run_case(case, self.root / "case")
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["expectation_met"])
        self.assertFalse(result["attempts"][0]["supported"])
        self.assertTrue((self.root / "case" / "trajectory.jsonl").is_file())


if __name__ == "__main__":
    unittest.main()
