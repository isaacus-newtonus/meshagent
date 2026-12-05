from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

import gmsh
import meshio

from mesh_agent.config import MeshSettings, MeshTask
from mesh_agent.step_evaluator import evaluate_step_mesh
from mesh_agent.step_mesher import create_demo_step, generate, load_step


class StepMeshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-step-")
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name)
        cls.step = cls.root / "plate.step"
        cls.output = cls.root / "mesh"
        gmsh.initialize([], readConfigFiles=False)
        gmsh.option.setNumber("General.Terminal", 0)
        try:
            create_demo_step(cls.step)
            solid, surfaces = load_step(cls.step)
            selected = tuple(surface["tag"] for surface in surfaces if surface["type"] == "Cylinder")
            task = MeshTask(cls.step, selected, MeshSettings(max_tetrahedra=30000))
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                cls.return_code = generate(task, cls.output, solid, surfaces)
        finally:
            gmsh.finalize()
        cls.report = json.loads((cls.output / "report.json").read_text(encoding="utf-8"))

    def test_generation_runs_independent_exported_mesh_audit(self):
        self.assertEqual(self.return_code, 0, self.report)
        self.assertEqual(self.report["status"], "passed")
        independent = self.report["attempts"][0]["independent_evaluation"]
        self.assertEqual(independent["status"], "passed", independent)
        self.assertEqual(independent["metrics"]["exterior_triangles"],
                         independent["metrics"]["boundary_triangles"])
        self.assertEqual(independent["metrics"]["nonpositive_or_nonfinite_jacobians"], 0)
        self.assertEqual(evaluate_step_mesh(self.output / "mesh.msh")["status"], "passed")

    def test_inverted_tetrahedron_is_rejected(self):
        mesh = meshio.gmsh.read(self.output / "mesh.msh")
        for index, block in enumerate(mesh.cells):
            if block.type == "tetra":
                block.data[0, 1], block.data[0, 2] = block.data[0, 2], block.data[0, 1]
                break
        path = self.root / "inverted.msh"
        meshio.write(path, mesh, file_format="gmsh22", binary=False)
        report = evaluate_step_mesh(path)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("nonpositive or nonfinite Jacobians" in failure for failure in report["failures"]))

    def test_missing_boundary_triangle_is_rejected(self):
        mesh = meshio.gmsh.read(self.output / "mesh.msh")
        for index, block in enumerate(mesh.cells):
            if block.type == "triangle":
                mesh.cells[index] = meshio.CellBlock("triangle", block.data[1:])
                for blocks in mesh.cell_data.values():
                    blocks[index] = blocks[index][1:]
                break
        path = self.root / "missing-boundary.msh"
        meshio.write(path, mesh, file_format="gmsh22", binary=False)
        report = evaluate_step_mesh(path)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("exterior tetrahedron faces" in failure for failure in report["failures"]))


if __name__ == "__main__":
    unittest.main()
