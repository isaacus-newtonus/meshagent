"""Regression checks for Phase 12 steady conduction."""

import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

import gmsh

from mesh_agent.physics.conduction import (
    generate_mesh, run, solve_conduction, verify_mesh,
)
from mesh_agent.physics.static_milestone import export_step


class ConductionTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.step = self.path / "geometry.step"
        self.mesh_path = self.path / "mesh.msh"
        gmsh.initialize([], readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("Mesh.RandomSeed", 1)
            export_step(self.step, 0.0)
            generate_mesh(self.step, self.mesh_path, 3.0)
        finally:
            gmsh.finalize()

    def test_analytic_temperature_flux_and_energy_balance(self):
        mesh, binding, audit = verify_mesh(self.mesh_path)
        _, _, result = solve_conduction(mesh, binding)
        self.assertEqual(audit["status"], "passed")
        self.assertLess(result["temperature_l2_error_k"], 1e-8)
        self.assertLess(result["temperature_max_error_k"], 1e-8)
        self.assertAlmostEqual(result["mean_dT_dx_k_per_mm"], -2.5, places=12)
        self.assertAlmostEqual(result["heat_flux_x_w_per_mm2"], 0.1125, places=12)
        self.assertAlmostEqual(result["total_heat_flow_w"], 16.2, places=10)
        self.assertLess(abs(result["energy_balance_residual_w"]), 1e-8)
        self.assertLess(result["relative_heat_flow_error"], 1e-8)

    def test_swapped_hot_and_cold_groups_are_rejected(self):
        swapped = self.path / "swapped.msh"
        names = {b'"hot_end"': b'"cold_end"', b'"cold_end"': b'"hot_end"'}
        payload, count = re.subn(
            rb'"(?:hot_end|cold_end)"', lambda match: names[match[0]],
            self.mesh_path.read_bytes(),
        )
        self.assertEqual(count, 2)
        swapped.write_bytes(payload)
        with self.assertRaisesRegex(ValueError, "wrong geometry"):
            verify_mesh(swapped)

    def test_invalid_material_and_boundary_values_are_rejected(self):
        mesh, binding, _ = verify_mesh(self.mesh_path)
        with self.assertRaisesRegex(ValueError, "conductivity"):
            solve_conduction(mesh, binding, conductivity=0.0)
        with self.assertRaisesRegex(ValueError, "temperatures"):
            solve_conduction(mesh, binding, hot_temperature=math.nan)

    def test_end_to_end_report(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "phase12"
            report = run(output)
            self.assertEqual(report["status"], "passed")
            self.assertEqual(len(report["levels"]), 2)
            self.assertTrue((output / "SHA256SUMS").is_file())
            for result in report["levels"].values():
                self.assertLess(result["temperature_l2_error_k"], 1e-8)
                self.assertLess(abs(result["energy_balance_residual_w"]), 1e-8)


if __name__ == "__main__":
    unittest.main()
