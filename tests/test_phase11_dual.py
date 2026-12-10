from pathlib import Path
import unittest

import numpy as np

from mesh_agent.physics.phase11_dual import (
    BAR_FIXED_COMPONENTS,
    _probe_values,
    analytic_end_ux,
    bar_planes,
    dwr_indicators,
    refined_dual,
    solve_bar_dual,
    spearman_correlation,
    tetra_volumes,
    true_energy_errors_analytic,
)
from mesh_agent.physics.phase11_dual_pilot import evaluate_gates
from mesh_agent.physics.static_milestone import (
    E,
    NU,
    TRACTION,
    export_step,
    generate_mesh,
    verified_mesh,
)


class DualUtilityTests(unittest.TestCase):
    def test_spearman_known_values(self):
        self.assertAlmostEqual(spearman_correlation([1, 2, 3, 4], [2, 4, 6, 8]), 1.0)
        self.assertAlmostEqual(spearman_correlation([1, 2, 3, 4], [8, 6, 4, 2]), -1.0)
        self.assertEqual(spearman_correlation([1, 1, 1, 1], [1, 2, 3, 4]), 0.0)

    def test_tetra_volumes_known_tet(self):
        points = np.array([
            [0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0],
        ])
        volumes = tetra_volumes(points, np.array([[0, 1, 2, 3]]))
        self.assertAlmostEqual(float(volumes[0]), 1.0 / 6.0)


class BarDualDegeneracyTests(unittest.TestCase):
    """The affine bar solution is reproduced exactly by P1 elements."""

    @classmethod
    def setUpClass(cls):
        import tempfile

        import gmsh

        cls._temp = tempfile.TemporaryDirectory(prefix="meshagent-dual-bar-")
        cls.addClassCleanup(cls._temp.cleanup)
        root = Path(cls._temp.name)
        gmsh.initialize([], readConfigFiles=False)
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.RandomSeed", 1)
        try:
            step = root / "bar.step"
            export_step(step, 0.0)
            mesh_path = root / "bar-h2.6.msh"
            generate_mesh(step, mesh_path, 0.0, 2.6)
        finally:
            gmsh.finalize()
        cls.mesh, cls.binding, _ = verified_mesh(mesh_path, 0.0)
        cls.planes = bar_planes(cls.mesh)
        cls.solution = solve_bar_dual(cls.mesh, cls.planes)

    def test_independent_dual_solve_residuals_and_proportionality(self):
        sol = self.solution
        self.assertLess(sol["primal_free_residual_rel"], 1e-8)
        self.assertLess(sol["dual_free_residual_rel"], 1e-8)
        self.assertLess(sol["dual_mid_free_residual_rel"], 1e-8)
        # Self-adjoint benchmark: dual is proportional to primal (verified, not copied).
        self.assertLess(sol["dual_proportionality_rel"], 1e-10)
        # The mid-slice diagnostic dual is a genuinely different adjoint.
        self.assertLess(sol["dual_mid_cosine_with_primal"], 0.999)

    def test_bar_target_error_is_machine_zero(self):
        sol = self.solution
        exact = analytic_end_ux()
        self.assertLess(abs(sol["end_mean_ux_mm"] - exact) / exact, 1e-9)

    def test_probes_reproduce_affine_field(self):
        points = np.asarray(self.mesh.p, dtype=float)
        exact_nodes = np.column_stack([
            points[0] * TRACTION / E,
            -NU * TRACTION / E * points[1],
            -NU * TRACTION / E * points[2],
        ])
        vector = np.empty(self.solution["basis"].N)
        for component in range(3):
            vector[self.solution["basis"].nodal_dofs[component]] = exact_nodes[:, component]
        values = _probe_values(self.solution["basis"], vector, points[:, :40])
        self.assertLess(float(np.max(np.abs(values - exact_nodes[:40]))), 1e-12)

    def test_dwr_vanishes_on_exact_bar_solution(self):
        refined = refined_dual(self.mesh, self.planes, BAR_FIXED_COMPONENTS)
        eta, total = dwr_indicators(
            self.mesh, self.solution["basis"], self.solution["displacement"],
            self.solution["dual_end"], refined,
            self.solution["lam"], self.solution["mu"], BAR_FIXED_COMPONENTS,
        )
        energy = true_energy_errors_analytic(
            self.mesh, self.solution["basis"], self.solution["displacement"],
            self.solution["lam"], self.solution["mu"],
        )
        self.assertLess(abs(total), 1e-12)
        self.assertLess(float(np.abs(eta).sum()), 1e-9)
        self.assertLess(float(energy.sum()), 1e-15)


class DualPilotGateTests(unittest.TestCase):
    def _level(self, rel_error, dwr_total, true_signed, spearman_dwr, spearman_wp4):
        return {
            "level": "h2.6",
            "rel_true_error": rel_error,
            "dwr_total_signed": dwr_total,
            "true_j_error_signed": true_signed,
            "spearman_dwr": spearman_dwr,
            "spearman_wp4": spearman_wp4,
            "primal_free_residual_rel": 1e-12,
            "dual_free_residual_rel": 1e-12,
            "reference_crosscheck_rel": 1e-9,
        }

    def test_gate_pass_and_failures(self):
        bar = [self._level(0.0, 0.0, 1e-18, 0.0, 0.0)]
        plate = [self._level(0.03, 2.7e-5, 3e-5, 0.8, 0.7)]
        self.assertTrue(evaluate_gates(bar, plate)["passed"])
        self.assertFalse(
            evaluate_gates(bar, [self._level(0.03, 2.7e-5, 3e-5, 0.6, 0.7)])["passed"]
        )
        self.assertFalse(
            evaluate_gates(bar, [self._level(0.03, 1e-6, 3e-5, 0.8, 0.7)])["passed"]
        )
        bad_residual = self._level(0.03, 2.7e-5, 3e-5, 0.8, 0.7)
        bad_residual["dual_free_residual_rel"] = 1e-4
        self.assertFalse(evaluate_gates(bar, [bad_residual])["passed"])


if __name__ == "__main__":
    unittest.main()
