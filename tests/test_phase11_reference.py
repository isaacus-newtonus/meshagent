"""Regression checks for Phase 11 reference accuracy diagnostics."""

import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import meshio
import numpy as np

from mesh_agent.physics.calculix import _annulus_stress, parse_dat
from mesh_agent.physics.phase11_reference import (
    E, LENGTH, TRACTION, annulus_integral, digest, duffy_rule,
    integration_diagnostics, relative_difference, run_case, summarize_reference,
)

ROOT = Path(__file__).resolve().parents[1]


class Phase11IntegrationTests(unittest.TestCase):
    def test_duffy_rule_has_reference_tetrahedron_volume(self):
        _, weights = duffy_rule(12)
        self.assertAlmostEqual(float(weights.sum()), 1.0 / 6.0, places=15)

    def test_annulus_integral_preserves_fully_inside_tetrahedron(self):
        vertices = np.array([[
            [20.0, 16.5, 0.0], [20.1, 16.5, 0.0],
            [20.0, 16.6, 0.0], [20.0, 16.5, 0.1],
        ]])
        determinant = np.linalg.det(
            (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1),
        )
        volume, value = annulus_integral(vertices, determinant, np.array([7.0]), 4.0)
        self.assertAlmostEqual(volume, float(determinant[0] / 6.0), places=15)
        self.assertAlmostEqual(value, 7.0, places=14)

    def test_annulus_integral_rejects_empty_region(self):
        vertices = np.array([[
            [0.0, 0.0, 0.0], [0.1, 0.0, 0.0],
            [0.0, 0.1, 0.0], [0.0, 0.0, 0.1],
        ]])
        determinant = np.linalg.det(
            (vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1),
        )
        with self.assertRaisesRegex(ValueError, "volume is empty"):
            annulus_integral(vertices, determinant, np.array([1.0]), 4.0)

    def test_archived_annulus_integration_passes_diagnostics(self):
        mesh_path = ROOT / "artifacts/phase8/v1/plate-r4/fine.msh"
        dat_path = ROOT / "artifacts/phase8/calculix-v1/plate-r4/fine/job.dat"
        data = meshio.gmsh.read(mesh_path)
        diagnostics = integration_diagnostics(data, parse_dat(dat_path)["stresses"], 4.0)
        self.assertTrue(all(diagnostics["gates"].values()), diagnostics["gates"])
        self.assertLess(diagnostics["volume_relative_error"], 0.002)
        self.assertLess(diagnostics["stress_refinement_delta"], 0.0005)

    def test_calculix_annulus_volume_is_not_scaled_by_one_sixth(self):
        mesh_path = ROOT / "artifacts/phase8/v1/plate-r4/fine.msh"
        dat_path = ROOT / "artifacts/phase8/calculix-v1/plate-r4/fine/job.dat"
        data = meshio.gmsh.read(mesh_path)
        _, volume = _annulus_stress(data, 4.0, parse_dat(dat_path)["stresses"])
        exact = math.pi * (6.0**2 - 4.0**2) * 6.0
        self.assertGreater(volume, 300.0)
        self.assertLess(relative_difference(volume, exact), 0.01)

    def test_integration_diagnostics_rejects_missing_stress_elements(self):
        data = SimpleNamespace(
            points=np.array([[20.0, 16.5, 0.0], [20.1, 16.5, 0.0],
                             [20.0, 16.6, 0.0], [20.0, 16.5, 0.1]]),
            cells_dict={"tetra": np.array([[0, 1, 2, 3]])},
        )
        with self.assertRaisesRegex(ValueError, "does not cover every tetrahedron"):
            integration_diagnostics(data, {}, 4.0)

    def test_run_case_leaves_level_directory_creation_to_solver(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "archive"
            (archive / "bar").mkdir(parents=True)
            step = archive / "bar" / "geometry.step"
            step.write_text("dummy step\n", encoding="utf-8")
            source_report = {"cases": {"bar": {"step_sha256": digest(step)}}}
            output = root / "output"
            output.mkdir()
            exact = TRACTION * LENGTH / E

            def fake_solve_level(step, mesh_path, radius, size, workdir, executable, timeout):
                self.assertFalse(workdir.exists())
                workdir.mkdir()
                mesh_path.write_bytes(b"dummy mesh")
                record = {
                    "level": mesh_path.stem,
                    "targets": {"end_mean_ux_mm": exact},
                }
                return record, object(), {}, {"end_mean_ux_mm": exact}

            with patch(
                "mesh_agent.physics.phase11_reference.solve_level",
                side_effect=fake_solve_level,
            ), patch(
                "mesh_agent.physics.phase11_reference.crosscheck_scikit",
                return_value={},
            ):
                report = run_case("bar", 0.0, archive, source_report, output, "ccx", 300)
            self.assertEqual(report["status"], "passed")


class Phase11ReferenceSummaryTests(unittest.TestCase):
    def setUp(self):
        self.records = [
            {
                "level": "fine",
                "targets": {"end_mean_ux_mm": 1.01, "annulus_mean_sigma_xx_mpa": 10.2},
                "integration": {"stress_refinement_delta": 0.0001},
            },
            {
                "level": "finer",
                "targets": {"end_mean_ux_mm": 1.005, "annulus_mean_sigma_xx_mpa": 10.1},
                "integration": {"stress_refinement_delta": 0.0001},
            },
            {
                "level": "finest",
                "targets": {"end_mean_ux_mm": 1.0, "annulus_mean_sigma_xx_mpa": 10.0},
                "integration": {"stress_refinement_delta": 0.0001},
            },
        ]

    def test_summary_uses_conservative_refinement_envelope(self):
        summary = summarize_reference(self.records)
        displacement = summary["end_mean_ux_mm"]
        stress = summary["annulus_mean_sigma_xx_mpa"]
        self.assertAlmostEqual(displacement["reference_uncertainty"], 0.005)
        self.assertAlmostEqual(stress["reference_uncertainty"], 0.01)
        self.assertFalse(displacement["levels"]["fine"]["accuracy_met"])
        self.assertTrue(displacement["levels"]["finest"]["accuracy_met"])
        self.assertFalse(stress["levels"]["fine"]["accuracy_met"])
        self.assertTrue(stress["levels"]["finest"]["accuracy_met"])

    def test_summary_rejects_uncertain_reference(self):
        self.records[0]["targets"]["annulus_mean_sigma_xx_mpa"] = 10.5
        self.records[1]["targets"]["annulus_mean_sigma_xx_mpa"] = 10.2
        with self.assertRaisesRegex(ValueError, "Reference uncertainty"):
            summarize_reference(self.records)


if __name__ == "__main__":
    unittest.main()
