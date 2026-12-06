"""Regression checks for Phase 12 WP4 radiation and extension assessment."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mesh_agent.physics.calculix import find_ccx
from mesh_agent.physics.conduction import CONDUCTIVITY, LENGTH, verify_mesh
from mesh_agent.physics.conduction_radiation import (
    EMISSIVITY, STEFAN_BOLTZMANN, analytic_heat_flux, analytic_surface_temperature,
    solve_radiation, validate_radiation_heat_input, write_radiation_heat_input,
)
from mesh_agent.physics.phase12_wp4 import assess_second_backend, run

ROOT = Path(__file__).resolve().parents[1]
try:
    CCX = find_ccx()
except FileNotFoundError:
    CCX = None


class RadiationUnitTests(unittest.TestCase):
    def test_analytic_surface_energy_balance(self):
        surface = analytic_surface_temperature()
        conduction = CONDUCTIVITY * (373.15 - surface) / LENGTH
        radiation = EMISSIVITY * STEFAN_BOLTZMANN * (surface**4 - 300.0**4)
        self.assertAlmostEqual(conduction, radiation, places=12)
        self.assertAlmostEqual(analytic_heat_flux(), conduction, places=12)

    def test_scikit_radiation_matches_analytic_solution(self):
        mesh, binding, _ = verify_mesh(ROOT / "artifacts/phase12/v1/h2p5/mesh.msh")
        _, _, _, result = solve_radiation(mesh, binding)
        self.assertLess(result["temperature_l2_error_k"], 0.05)
        self.assertLess(result["relative_heat_flow_error"], 1e-6)
        self.assertLess(abs(result["energy_balance_residual_w"]), 1e-8)

    def test_radiation_input_uses_physical_constants_and_faces(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.inp"
            metadata = write_radiation_heat_input(
                ROOT / "artifacts/phase12/v1/h2p5/mesh.msh", path,
            )
            text = path.read_text()
            self.assertIn("*PHYSICAL CONSTANTS, ABSOLUTE ZERO=0", text)
            self.assertIn("STEFAN BOLTZMANN=", text)
            self.assertIn("*RADIATE", text)
            self.assertIn("HOT_END, 11, 11,", text)
            self.assertGreater(metadata["radiation_face_count"], 0)
            validation = validate_radiation_heat_input(path)
            self.assertEqual(validation["radiation_face_count"], metadata["radiation_face_count"])

    def test_invalid_radiation_parameters_are_rejected(self):
        with TemporaryDirectory() as directory:
            for kwargs in (
                {"emissivity": 1.1},
                {"sink_temperature": 0.0},
                {"stefan_boltzmann": 0.0},
            ):
                with self.subTest(kwargs=kwargs):
                    with self.assertRaises(ValueError):
                        write_radiation_heat_input(
                            ROOT / "artifacts/phase12/v1/h2p5/mesh.msh",
                            Path(directory) / "job.inp", **kwargs,
                        )


class ExtensionAssessmentTests(unittest.TestCase):
    def test_backend_assessment_is_explicit(self):
        assessment = assess_second_backend()
        self.assertEqual(assessment["gmsh"]["status"], "available")
        self.assertIn(assessment["netgen"]["status"], {"not_usable", "candidate"})
        self.assertIn(assessment["snappyhexmesh"]["status"], {"not_installed", "available"})
        self.assertIn("recommendation", assessment)


@unittest.skipIf(CCX is None, "CalculiX ccx executable is not installed")
class Phase12WP4IntegrationTests(unittest.TestCase):
    def test_end_to_end_radiation_and_assessment(self):
        with TemporaryDirectory() as directory:
            report = run(Path(directory) / "wp4", ROOT / "artifacts/phase12/v1", CCX)
            self.assertEqual(report["status"], "passed")
            self.assertEqual(set(report["radiation"]), {"h2p5", "h1p5"})
            self.assertTrue(report["external_case_candidates"])
            for result in report["radiation"].values():
                self.assertLessEqual(
                    result["comparison"]["temperature_max_abs_difference_k"], 1e-3,
                )
                self.assertLessEqual(
                    result["comparison"]["heat_flux_max_relative_difference"], 1e-4,
                )


if __name__ == "__main__":
    unittest.main()
