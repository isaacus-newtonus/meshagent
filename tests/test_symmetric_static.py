"""Regression checks for symmetric two-hole static solves."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mesh_agent.geometry3d import analyze_step
from mesh_agent.physics.calculix import find_ccx
from mesh_agent.physics.symmetric_static import (
    REGIONS, SymmetricPlateTemplate, bind_template, create_step,
    feature_disappearance_cases, run, run_clarified_design, run_design,
)

try:
    CCX = find_ccx()
except FileNotFoundError:
    CCX = None


class SymmetricStaticUnitTests(unittest.TestCase):
    def test_template_and_semantic_binding(self):
        template = SymmetricPlateTemplate(4.0)
        template.validate()
        with TemporaryDirectory() as directory:
            step = create_step(Path(directory) / "geometry.step", template)
            analysis = analyze_step(step)
            binding = bind_template(analysis, template)
        self.assertTrue(binding["coverage"]["complete"])
        self.assertEqual(set(binding["regions"]), set(REGIONS))
        self.assertEqual(binding["regions"]["bore_left"]["mapping_type"], "one_to_one")
        self.assertEqual(binding["regions"]["bore_right"]["mapping_type"], "one_to_one")
        self.assertNotEqual(binding["regions"]["bore_left"]["selected_tag"],
                            binding["regions"]["bore_right"]["selected_tag"])

    def test_feature_disappearance_is_rejected(self):
        template = SymmetricPlateTemplate(4.0)
        with TemporaryDirectory() as directory:
            step = create_step(Path(directory) / "geometry.step", template)
            analysis = analyze_step(step)
            report = feature_disappearance_cases(analysis, template)
        self.assertEqual(set(report), {"bore_left", "bore_right", "load_end", "fixed_end"})
        self.assertTrue(all(case["status"] == "passed" for case in report.values()))

    def test_invalid_symmetric_centers_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "symmetric"):
            SymmetricPlateTemplate(4.0, hole_centers=((10.0, 12.0), (30.0, 10.0))).validate()


@unittest.skipIf(CCX is None, "CalculiX ccx executable is not installed")
class SymmetricStaticIntegrationTests(unittest.TestCase):
    def test_design_solve_matches_between_solvers(self):
        with TemporaryDirectory() as directory:
            result = run_design(SymmetricPlateTemplate(4.0), Path(directory) / "design",
                                executable=CCX, mesh_size=3.0)
        for field in ("end_mean_ux_mm", "left_annulus_sigma_xx_mpa",
                      "right_annulus_sigma_xx_mpa"):
            expected = result["scikit_result"][field]
            actual = result["calculix_result"][field]
            self.assertLess(abs(actual - expected) / abs(expected), 1e-6)
        for field in ("left_annulus_integrated_volume_mm3",
                      "right_annulus_integrated_volume_mm3"):
            expected = result["scikit_result"][field]
            actual = result["calculix_result"][field]
            self.assertLess(abs(actual - expected) / expected, 1e-6)
        self.assertLess(result["scikit_result"]["relative_force_residual"], 1e-6)
        self.assertLess(result["calculix_result"]["relative_force_residual"], 1e-6)

    def test_clarified_design_runs_full_solve(self):
        with TemporaryDirectory() as directory:
            report = run_clarified_design(
                SymmetricPlateTemplate(4.0), Path(directory) / "clarified",
                executable=CCX, mesh_size=3.0,
            )
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["resolutions"]["bore_left"]["status"], "resolved")
        self.assertEqual(report["resolutions"]["bore_right"]["status"], "resolved")
        self.assertEqual(report["design"]["cad_binding"]["regions"]["bore_left"]["selected_tag"],
                         report["selections"]["bore_left"])

    def test_two_radii_run_and_compare(self):
        with TemporaryDirectory() as directory:
            report = run(Path(directory) / "symmetric", executable=CCX, mesh_size=3.0)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["summary"]["design_versions"], 2)
        self.assertGreater(report["comparison"]["target_delta"]["scikit_result"]
                           ["end_mean_ux_mm"]["relative_change"], 0.0)


if __name__ == "__main__":
    unittest.main()
