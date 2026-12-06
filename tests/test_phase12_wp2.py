"""Regression checks for Phase 12 WP2 conduction cross-solver migration."""

from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest

import gmsh
import numpy as np

from mesh_agent.physics.calculix import find_ccx
from mesh_agent.physics.conduction import (
    generate_perforated_mesh, solve_conduction, verify_mesh,
    verify_perforated_mesh,
)
from mesh_agent.physics.conduction_calculix import (
    compare_heat_fields, parse_heat_dat, validate_heat_input, write_heat_input,
)
from mesh_agent.physics.phase12_wp2 import run
from mesh_agent.physics.static_revision import PlateTemplate, export_transformed_step

ROOT = Path(__file__).resolve().parents[1]
try:
    CCX = find_ccx()
except FileNotFoundError:
    CCX = None


class CalculiXConductionUnitTests(unittest.TestCase):
    def test_input_uses_thermal_element_dof11_and_outputs(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.inp"
            metadata = write_heat_input(
                ROOT / "artifacts/phase12/v1/h2p5/mesh.msh", path,
            )
            text = path.read_text()
            self.assertIn("*ELEMENT, TYPE=DC3D4, ELSET=EALL", text)
            self.assertIn("*CONDUCTIVITY", text)
            self.assertIn("*INITIAL CONDITIONS, TYPE=TEMPERATURE", text)
            self.assertIn("HOT_END, 11, 11, 100", text)
            self.assertIn("COLD_END, 11, 11, 0", text)
            self.assertIn("NT", text)
            self.assertIn("HFL", text)
            self.assertEqual(metadata["element_type"], "DC3D4")
            self.assertEqual(validate_heat_input(path)["boundary"]["HOT_END"], (11, 11, 100.0))

    def test_invalid_conductivity_is_rejected(self):
        with TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "conductivity"):
                write_heat_input(
                    ROOT / "artifacts/phase12/v1/h2p5/mesh.msh",
                    Path(directory) / "job.inp", conductivity=0.0,
                )

    def test_missing_hot_group_is_rejected(self):
        with TemporaryDirectory() as directory:
            source = ROOT / "artifacts/phase12/v1/h2p5/mesh.msh"
            modified = Path(directory) / "missing-hot.msh"
            modified.write_bytes(source.read_bytes().replace(b'"hot_end"', b'"other_end"'))
            with self.assertRaisesRegex(ValueError, "missing hot_end"):
                write_heat_input(modified, Path(directory) / "job.inp")

    def test_dat_parser_reads_temperature_and_heat_flux(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.dat"
            path.write_text(
                " temperatures for set NALL and time 1.0\n"
                " 1 100.0\n 2 0.0\n"
                " heat flux (elem, integ.pnt.,qx,qy,qz) for set EALL and time 1.0\n"
                " 1 1 0.1 0.0 0.0\n",
            )
            tables = parse_heat_dat(path)
            self.assertEqual(tables["temperatures"], {1: 100.0, 2: 0.0})
            np.testing.assert_allclose(tables["heat_flux"][1][0], [0.1, 0.0, 0.0])

    def test_field_comparison(self):
        comparison = compare_heat_fields(
            np.array([100.0, 0.0]), np.array([[0.1, 0.0, 0.0]]),
            np.array([100.0, 0.0]), np.array([[0.1, 0.0, 0.0]]),
        )
        self.assertEqual(comparison["temperature_max_abs_difference_k"], 0.0)
        self.assertEqual(comparison["heat_flux_max_relative_difference"], 0.0)


class PerforatedConductionTests(unittest.TestCase):
    def test_perforated_mesh_and_energy_balance(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            step = export_transformed_step(root / "geometry.step", PlateTemplate(4.0))
            mesh_path = root / "mesh.msh"
            gmsh.initialize([], readConfigFiles=False)
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                gmsh.option.setNumber("Mesh.RandomSeed", 1)
                generate_perforated_mesh(step, mesh_path, 4.0, 2.6)
            finally:
                gmsh.finalize()
            mesh, binding, audit = verify_perforated_mesh(mesh_path, 4.0)
            _, _, result = solve_conduction(mesh, binding, analytic_bar=False)
            self.assertEqual(audit["status"], "passed")
            self.assertIn("bore", binding)
            self.assertIsNone(result["temperature_l2_error_k"])
            self.assertGreater(result["total_heat_flow_w"], 0.0)
            self.assertLess(abs(result["energy_balance_residual_w"]), 1e-8)

    def test_swapped_hot_cold_groups_are_rejected(self):
        with TemporaryDirectory() as directory:
            source = ROOT / "artifacts/phase12/v1/h2p5/mesh.msh"
            swapped = Path(directory) / "swapped.msh"
            names = {b'"hot_end"': b'"cold_end"', b'"cold_end"': b'"hot_end"'}
            payload, count = re.subn(
                rb'"(?:hot_end|cold_end)"', lambda match: names[match[0]],
                source.read_bytes(),
            )
            self.assertEqual(count, 2)
            swapped.write_bytes(payload)
            with self.assertRaisesRegex(ValueError, "wrong geometry"):
                verify_mesh(swapped)


@unittest.skipIf(CCX is None, "CalculiX ccx executable is not installed")
class Phase12WP2IntegrationTests(unittest.TestCase):
    def test_end_to_end_cross_solver_and_revision_migration(self):
        with TemporaryDirectory() as directory:
            report = run(Path(directory) / "wp2", ROOT / "artifacts/phase12/v1", CCX)
            self.assertEqual(report["status"], "passed")
            self.assertEqual(set(report["bar"]), {"h2p5", "h1p5"})
            self.assertEqual(set(report["cases"]), {"plate-r4", "plate-r6"})
            for result in list(report["bar"].values()) + list(report["cases"].values()):
                self.assertLessEqual(
                    result["comparison"]["temperature_max_abs_difference_k"], 1e-4,
                )
                self.assertLessEqual(
                    result["comparison"]["heat_flux_max_relative_difference"], 1e-5,
                )


if __name__ == "__main__":
    unittest.main()
