"""Regression checks for semantic boundary transfer in the static benchmark."""

from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

import gmsh

from mesh_agent.physics.static_milestone import (
    elastic_solve, export_step, generate_mesh, verified_mesh,
)
from mesh_agent.physics.static_verification import solve_reference


class StaticBenchmarkTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        step = self.path / "geometry.step"
        self.mesh = self.path / "bar.msh"
        gmsh.initialize([], readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            export_step(step, 0.0)
            generate_mesh(step, self.mesh, 0.0, 3.0)
        finally:
            gmsh.finalize()

    def test_bar_matches_analytic_solution_and_load(self):
        mesh, binding, _ = verified_mesh(self.mesh, 0.0)
        result = elastic_solve(mesh, binding, 0.0)
        self.assertLess(result["relative_analytic_error"], 1e-9)
        self.assertAlmostEqual(result["applied_force_n"][0], 1440.0)
        self.assertAlmostEqual(result["reaction_force_n"][0], -1440.0)

    def test_swapped_load_and_support_are_rejected_even_with_valid_mesh(self):
        swapped = self.path / "swapped.msh"
        names = {b'"fixed_end"': b'"load_end"', b'"load_end"': b'"fixed_end"'}
        original = self.mesh.read_bytes()
        modified, count = re.subn(rb'"(?:fixed_end|load_end)"', lambda m: names[m[0]], original)
        self.assertEqual(count, 2)
        swapped.write_bytes(modified)
        with self.assertRaisesRegex(ValueError, "Mesh group on the wrong geometry: fixed_end"):
            verified_mesh(swapped, 0.0)

    def test_independent_bar_assembly_agrees_in_both_unit_systems(self):
        mesh, binding, _ = verified_mesh(self.mesh, 0.0)
        expected = elastic_solve(mesh, binding, 0.0)
        for scale in (1.0, 0.001):
            with self.subTest(length_scale=scale):
                result = solve_reference(self.mesh, 0.0, length_scale=scale)
                self.assertAlmostEqual(result["end_mean_ux_mm"], expected["end_mean_ux_mm"], places=12)
                self.assertAlmostEqual(result["applied_force_n"], 1440.0)
                self.assertAlmostEqual(result["reaction_force_n"][0], -1440.0)
