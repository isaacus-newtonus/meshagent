"""Regression checks for Phase 12 WP3 manufactured and convective conduction."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mesh_agent.physics.calculix import find_ccx
from mesh_agent.physics.conduction import verify_mesh
from mesh_agent.physics.conduction_convection import (
    solve_convection, validate_convection_heat_input, write_convection_heat_input,
)
from mesh_agent.physics.conduction_manufactured import solve_manufactured
from mesh_agent.physics.conduction_calculix import (
    validate_manufactured_heat_input, write_manufactured_heat_input,
)
from mesh_agent.physics.phase12_wp3 import run

ROOT = Path(__file__).resolve().parents[1]
try:
    CCX = find_ccx()
except FileNotFoundError:
    CCX = None


class ManufacturedConductionTests(unittest.TestCase):
    def test_scikit_manufactured_solution_meets_gate(self):
        mesh, _, _ = verify_mesh(ROOT / "artifacts/phase12/v1/h2p5/mesh.msh")
        _, _, _, result = solve_manufactured(mesh)
        self.assertLessEqual(result["temperature_l2_error_k"], 0.05)
        self.assertLessEqual(result["temperature_h1_error_k_per_mm"], 0.02)
        self.assertLess(abs(result["energy_balance_residual_w"]), 1e-8)
        self.assertAlmostEqual(result["total_source_w"], 0.1152, places=12)

    def test_manufactured_input_uses_body_flux_and_dof11(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.inp"
            metadata = write_manufactured_heat_input(
                ROOT / "artifacts/phase12/v1/h2p5/mesh.msh", path,
            )
            text = path.read_text()
            self.assertIn("*DFLUX", text)
            self.assertIn("EALL, BF, 0.00002", text)
            self.assertIn(", 11, 11,", text)
            self.assertEqual(metadata["body_flux_w_per_mm3"], 0.00002)
            self.assertEqual(
                validate_manufactured_heat_input(path)["body_flux_w_per_mm3"],
                0.00002,
            )

    def test_manufactured_input_rejects_missing_body_flux(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.inp"
            write_manufactured_heat_input(
                ROOT / "artifacts/phase12/v1/h2p5/mesh.msh", path,
            )
            path.write_text(path.read_text().replace("*DFLUX\nEALL, BF, 0.00002\n", ""))
            with self.assertRaisesRegex(ValueError, "missing body flux"):
                validate_manufactured_heat_input(path)


class ConvectionConductionTests(unittest.TestCase):
    def test_scikit_convection_matches_analytic_solution(self):
        mesh, binding, _ = verify_mesh(ROOT / "artifacts/phase12/v1/h2p5/mesh.msh")
        _, _, _, result = solve_convection(mesh, binding)
        self.assertLess(result["temperature_l2_error_k"], 0.05)
        self.assertLess(result["relative_heat_flow_error"], 1e-6)
        self.assertLess(abs(result["energy_balance_residual_w"]), 1e-8)

    def test_convection_input_uses_film_faces(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.inp"
            metadata = write_convection_heat_input(
                ROOT / "artifacts/phase12/v1/h2p5/mesh.msh", path,
            )
            text = path.read_text()
            self.assertIn("*FILM", text)
            self.assertIn("HOT_END, 11, 11, 100", text)
            self.assertGreater(metadata["film_face_count"], 0)
            validation = validate_convection_heat_input(path)
            self.assertEqual(validation["film_face_count"], metadata["film_face_count"])
            self.assertEqual(validation["film_coefficient_w_per_mm2_k"], 0.01)

    def test_invalid_film_coefficient_is_rejected(self):
        with TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "Film coefficient"):
                write_convection_heat_input(
                    ROOT / "artifacts/phase12/v1/h2p5/mesh.msh",
                    Path(directory) / "job.inp", film_coefficient=0.0,
                )


@unittest.skipIf(CCX is None, "CalculiX ccx executable is not installed")
class Phase12WP3IntegrationTests(unittest.TestCase):
    def test_end_to_end_manufactured_and_convection(self):
        with TemporaryDirectory() as directory:
            report = run(Path(directory) / "wp3", ROOT / "artifacts/phase12/v1", CCX)
            self.assertEqual(report["status"], "passed")
            self.assertEqual(set(report["manufactured"]), {"h2p5", "h1p5"})
            self.assertEqual(set(report["convection"]), {"h2p5", "h1p5"})
            for group in ("manufactured", "convection"):
                for result in report[group].values():
                    self.assertLessEqual(
                        result["comparison"]["temperature_max_abs_difference_k"], 1e-4,
                    )
                    self.assertLessEqual(
                        result["comparison"]["heat_flux_max_relative_difference"], 1e-5,
                    )


if __name__ == "__main__":
    unittest.main()
