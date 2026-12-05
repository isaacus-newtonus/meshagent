from pathlib import Path
import tempfile
import unittest

import numpy as np

from mesh_agent.physics import (
    ManufacturedSolution,
    adaptive_solve,
    exact_errors,
    load_mesh,
    residual_indicators,
    solve_poisson,
    target_size_field,
    uniform_solve,
)
from mesh_agent.physics.experiment import run_case
from mesh_agent.planar_mesher import export_candidate


class Phase6PhysicsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-physics-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def _mesh(self, case):
        path = self.root / f"{case}.msh"
        export_candidate(case, path, sizing=(None, None), global_size_mm=5.0)
        return load_mesh(path)

    def test_manufactured_solution_converges_on_rectangle_and_l_shape(self):
        for case in ("rectangle", "l-shape"):
            with self.subTest(case=case):
                mesh = self._mesh(case)
                records = []
                for _ in range(3):
                    basis, coefficients = solve_poisson(mesh, ManufacturedSolution())
                    errors = exact_errors(basis, coefficients, ManufacturedSolution())
                    estimator = float(np.sqrt(residual_indicators(basis, coefficients, ManufacturedSolution()).sum()))
                    records.append((errors["l2_error"], errors["h1_error"], estimator))
                    mesh = mesh.refined()
                self.assertLess(records[2][0], records[1][0])
                self.assertLess(records[1][0], records[0][0])
                self.assertLess(records[2][1], records[1][1])
                self.assertLess(records[1][1], records[0][1])
                self.assertLess(records[2][2], records[0][2])

    def test_residual_indicators_and_target_sizes_are_valid(self):
        mesh = self._mesh("rectangle")
        basis, coefficients = solve_poisson(mesh, ManufacturedSolution())
        indicators = residual_indicators(basis, coefficients, ManufacturedSolution())
        target = target_size_field(mesh, indicators)
        self.assertEqual(indicators.shape, (mesh.nelements,))
        self.assertTrue(np.all(indicators >= 0))
        self.assertTrue(np.all(np.isfinite(target)))
        self.assertTrue(np.all(target > 0))

    def test_adaptive_refinement_preserves_area_and_boundary_values(self):
        mesh = self._mesh("l-shape")
        result = adaptive_solve(mesh, max_levels=3)
        records = result["records"]
        self.assertLess(records[-1]["l2_error"], records[0]["l2_error"])
        self.assertTrue(all(record["boundary_condition_max_error"] < 1e-12 for record in records))
        self.assertTrue(all(abs(record["area_mm2"] - 624.0) < 1e-8 for record in records))
        self.assertTrue(all(record["marked_elements"] > 0 for record in records[:-1]))

    def test_physics_case_benchmark_records_matched_budget_comparison(self):
        result = run_case("rectangle", self.root / "benchmark")
        self.assertEqual(result["case"], "rectangle")
        self.assertTrue(result["boundary_mapping_preserved"])
        self.assertTrue(result["matched_comparison"])
        self.assertEqual(result["linear_elasticity"], "NOT RUN")
        self.assertEqual(result["cfd"], "NOT RUN")
        uniform = uniform_solve(self._mesh("rectangle"), levels=1)
        self.assertLess(uniform["records"][-1]["l2_error"], uniform["records"][0]["l2_error"])


if __name__ == "__main__":
    unittest.main()
