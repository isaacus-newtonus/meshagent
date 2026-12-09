import math
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import meshio
import numpy as np

from mesh_agent.planar_mesher import LOCAL_SIZING, run
from mesh_agent.planar_evaluator import CASES, Rectangle, clipped_triangle_area, evaluate, triangle_statistics


class PlanarMeshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-2d-")
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name)
        cls.reports = {case: run(case, cls.root / case) for case in CASES if case != "double-hole"}

    def test_exported_cases_and_reproducibility(self):
        for case, reference in self.reports.items():
            with self.subTest(case=case):
                plate = CASES[case]
                self.assertEqual(reference["status"], "passed", reference["failures"])
                fresh = run(case, self.root / f"repeat-{case}")
                self.assertEqual(fresh, reference)
                mesh_path = self.root / case / "mesh.msh"
                reread = evaluate(mesh_path, case)
                self.assertEqual(reread["status"], "passed", reread["failures"])
                self.assertEqual(reread["metrics"], reference["metrics"])
                self.assertEqual(set(reread["metrics"]["boundaries"]), set(plate.boundaries))
                self.assertEqual(reread["metrics"]["euler_characteristic"],
                                 1 - len(plate.holes) - len(plate.obstacles))

    def test_l_shape_detects_triangles_intruding_into_notch(self):
        rectangle = Rectangle("test", 0.0, 0.0, 1.0, 1.0)
        bridging = np.array([[-1.0, 0.0], [2.0, 0.0], [0.5, 3.0]])
        self.assertAlmostEqual(clipped_triangle_area(bridging, rectangle), 1.0)

        mesh = meshio.gmsh.read(self.root / "l-shape" / "mesh.msh")
        boundary_nodes = np.unique(mesh.get_cells_type("line"))
        interior = np.setdiff1d(np.arange(len(mesh.points)), boundary_nodes)
        node = min(interior, key=lambda index: np.linalg.norm(mesh.points[index, :2] - (16.0, 10.0)))
        mesh.points[node, :2] = (18.0, 12.0)
        path = self.root / "intrudes-into-notch.msh"
        meshio.write(path, mesh, file_format="gmsh22", binary=False)
        report = evaluate(path, "l-shape")
        self.assertEqual(report["status"], "failed")
        self.assertIn("Triangles overlap excluded region 'notch'", report["failures"])

    def test_gap_rejects_coarse_mesh_and_retains_failed_candidate(self):
        output = self.root / "gap-without-refinement"
        with patch.dict(LOCAL_SIZING, {"narrow-gap": (None, None)}):
            report = run("narrow-gap", output)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failure_code"], "mesh_evaluation_failed")
        self.assertTrue(any("fewer than 4 triangle spans" in failure for failure in report["failures"]))
        self.assertTrue((output / "candidate.msh").is_file())
        self.assertFalse((output / "mesh.msh").exists())

        good = self.reports["narrow-gap"]["metrics"]["gap"]
        self.assertAlmostEqual(good["width_mm"], 0.8)
        for section in good["cross_sections"]:
            self.assertGreaterEqual(section["triangle_spans"], 4)
            self.assertAlmostEqual(section["covered_width_mm"], good["width_mm"])

    def test_narrow_gap_variants_have_expected_geometry(self):
        expected_widths = {
            "narrow-gap-training": 1.2,
            "narrow-gap-validation": 1.0,
            "narrow-gap-unseen": 0.9,
            "narrow-gap-unseen-v2": 1.1,
            "narrow-gap-unseen-v3": 1.0,
        }
        for case, width in expected_widths.items():
            with self.subTest(case=case):
                report = self.reports[case]
                self.assertEqual(report["status"], "passed", report["failures"])
                self.assertAlmostEqual(report["metrics"]["gap"]["width_mm"], width)
                self.assertGreaterEqual(report["metrics"]["triangles"], 4)
        self.assertNotEqual(CASES["narrow-gap-unseen"].obstacles, CASES["narrow-gap"].obstacles)
        self.assertEqual(CASES["narrow-gap-unseen"].obstacles[0].y_min, 4.0)
        self.assertEqual(CASES["narrow-gap-unseen"].obstacles[0].y_max, 20.0)

    def test_generation_timeout_cleans_partial_export(self):
        output = self.root / "timed-out"

        def interrupt(command, **kwargs):
            self.assertEqual(kwargs["timeout"], 0.25)
            Path(command[-2]).write_text("partial export", encoding="utf-8")
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])

        with patch("mesh_agent.planar_mesher.subprocess.run", side_effect=interrupt):
            report = run("rectangle", output, timeout_s=0.25)

        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failure_code"], "generation_timeout")
        self.assertEqual(report["generator"]["timeout_s"], 0.25)
        self.assertEqual({entry.name for entry in output.iterdir()}, {"report.json"})

    def test_invalid_timeout_and_empty_mesh(self):
        output = self.root / "invalid-timeout"
        for timeout in (0, -1, math.inf, math.nan):
            with self.subTest(timeout=timeout), self.assertRaisesRegex(ValueError, "finite positive"):
                run("rectangle", output, timeout_s=timeout)
        self.assertFalse(output.exists())

        path = self.root / "empty.msh"
        path.write_text("$MeshFormat\n2.2 0 8\n$EndMeshFormat\n$Nodes\n0\n$EndNodes\n$Elements\n0\n$EndElements\n",
                        encoding="utf-8")
        report = evaluate(path, "rectangle")
        self.assertEqual(report["status"], "failed")
        self.assertTrue(report["failures"])

    def test_double_hole_selective_refinement_and_wrong_target(self):
        unspecified = self.root / "double-hole-unspecified"
        with self.assertRaisesRegex(ValueError, "requires --refine"):
            run("double-hole", unspecified)
        self.assertFalse(unspecified.exists())

        for side, other in (("left", "right"), ("right", "left")):
            with self.subTest(side=side):
                output = self.root / f"double-hole-{side}"
                report = run("double-hole", output, refine=side)
                self.assertEqual(report["status"], "passed", report["failures"])
                self.assertEqual(report["refined_boundary"], f"hole_{side}")
                self.assertEqual(report["metrics"]["euler_characteristic"], -1)
                boundaries = report["metrics"]["boundaries"]
                self.assertEqual(set(boundaries), set(CASES["double-hole"].boundaries))
                self.assertGreater(boundaries[f"hole_{side}"]["segments"], boundaries[f"hole_{other}"]["segments"])
                self.assertLess(report["metrics"]["refined_to_coarse_edge_ratio"], 0.5)
                self.assertEqual(evaluate(output / "mesh.msh", "double-hole", refine=side)["metrics"],
                                 report["metrics"])

                wrong = evaluate(output / "mesh.msh", "double-hole", refine=other)
                self.assertEqual(wrong["status"], "failed")
                self.assertTrue(any("must be at most half" in reason for reason in wrong["failures"]))

                mesh = meshio.gmsh.read(output / "mesh.msh")
                tags = mesh.field_data
                tags["hole_left"], tags["hole_right"] = tags["hole_right"], tags["hole_left"]
                swapped = output / "swapped.msh"
                meshio.write(swapped, mesh, file_format="gmsh22", binary=False)
                wrong_labels = evaluate(swapped, "double-hole", refine=side)
                self.assertEqual(wrong_labels["status"], "failed")
                for name in ("hole_left", "hole_right"):
                    self.assertIn(f"Boundary {name!r} does not lie on its analytic circle", wrong_labels["failures"])

    def test_triangle_metrics_against_equilateral_reference(self):
        points = np.array([[0, 0], [2, 0], [1, math.sqrt(3)]])
        metrics = triangle_statistics(points, np.array([[0, 1, 2]]))
        self.assertAlmostEqual(metrics["minimum_signed_area_mm2"], math.sqrt(3))
        self.assertAlmostEqual(metrics["min_shape_quality"], 1.0)
        self.assertAlmostEqual(metrics["min_angle_deg"], 60.0)
        self.assertEqual(metrics["low_shape_quality_fraction"], 0)

        thin = np.array([[0, 0], [2, 0], [1, 0.01]])
        self.assertEqual(triangle_statistics(thin, np.array([[0, 1, 2]]))["low_shape_quality_fraction"], 1)

    def test_corrupt_meshes_fail_independent_readback(self):
        for fault in ("inverted", "degenerate", "missing-edge", "swapped-labels"):
            with self.subTest(fault=fault):
                mesh = meshio.gmsh.read(self.root / "single-hole" / "mesh.msh")
                if fault == "swapped-labels":
                    mesh.field_data["left"], mesh.field_data["right"] = (
                        mesh.field_data["right"], mesh.field_data["left"]
                    )
                elif fault == "missing-edge":
                    index = next(i for i, block in enumerate(mesh.cells) if block.type == "line")
                    mesh.cells[index] = meshio.CellBlock("line", mesh.cells[index].data[1:])
                    for blocks in mesh.cell_data.values():
                        blocks[index] = blocks[index][1:]
                else:
                    triangle = next(block.data[0] for block in mesh.cells if block.type == "triangle")
                    if fault == "inverted":
                        triangle[1], triangle[2] = triangle[2], triangle[1]
                    else:
                        triangle[1] = triangle[0]

                path = self.root / f"{fault}.msh"
                meshio.write(path, mesh, file_format="gmsh22", binary=False)
                result = evaluate(path, "single-hole")
                self.assertEqual(result["status"], "failed")
                expected = {
                    "inverted": "degenerate or inverted",
                    "degenerate": "degenerate or inverted",
                    "missing-edge": "cover all exterior triangle edges",
                    "swapped-labels": "expected rectangle side",
                }
                self.assertTrue(any(expected[fault] in reason for reason in result["failures"]), result)


if __name__ == "__main__":
    unittest.main()
