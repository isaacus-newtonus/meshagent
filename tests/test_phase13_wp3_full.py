from pathlib import Path
import tempfile
import unittest

from mesh_agent.physics import phase13_design as design_module
from mesh_agent.physics.phase13_design import Design
from mesh_agent.physics.phase13_wp3_full import (
    compute_robust_factors,
    kirsch_annulus_mean_sigma_xx,
    load_config,
    patched_constants,
    robust_evaluation,
    select_search_designs,
)


class Wp3FullConfigTests(unittest.TestCase):
    def test_frozen_config_cases(self):
        config = load_config()
        self.assertEqual(config["work_package"], "WP3-full")
        self.assertEqual(len(config["perturbation_study"]["material_load_cases"]), 10)
        self.assertEqual(len(config["perturbation_study"]["geometry_cases"]), 6)
        self.assertEqual(config["gates"]["scaling_relative_tolerance"], 0.01)


class PatchedConstantsTests(unittest.TestCase):
    def test_restore_including_poisson(self):
        original = (design_module.E, design_module.TRACTION, design_module.NU)
        with patched_constants(youngs_factor=0.9, traction_factor=1.1, poisson_ratio=0.27):
            self.assertAlmostEqual(design_module.E, original[0] * 0.9)
            self.assertAlmostEqual(design_module.TRACTION, original[1] * 1.1)
            self.assertAlmostEqual(design_module.NU, 0.27)
        self.assertEqual(
            (design_module.E, design_module.TRACTION, design_module.NU), original
        )

    def test_restore_on_exception(self):
        original = (design_module.E, design_module.TRACTION, design_module.NU)
        with self.assertRaises(RuntimeError):
            with patched_constants(poisson_ratio=0.33):
                raise RuntimeError("boom")
        self.assertEqual(
            (design_module.E, design_module.TRACTION, design_module.NU), original
        )


class RobustFactorTests(unittest.TestCase):
    def _study(self):
        def case(name, group, disp, stress):
            return {"name": name, "group": group, "status": "passed",
                    "targets": {"end_mean_ux_mm": disp,
                                "annulus_mean_sigma_xx_mpa": stress}}
        return [{
            "label": "cand",
            "cases": {
                "nominal": case("nominal", "material_load", 0.002, 10.0),
                "worst_ET": case("worst_ET", "material_load", 0.0024444, 11.0),
                "nu_high": case("nu_high", "material_load", 0.0021, 10.4),
                "radius_plus": case("radius_plus", "geometry", 0.0022, 11.5),
                "thickness_minus": {"name": "thickness_minus", "group": "geometry",
                                     "status": "excluded_domain"},
            },
        }]

    def test_factors_take_worst_ratio_and_skip_excluded(self):
        info = compute_robust_factors(self._study())
        self.assertAlmostEqual(info["factors"]["end_mean_ux_mm"], 1.2222, places=3)
        self.assertAlmostEqual(info["factors"]["annulus_mean_sigma_xx_mpa"], 1.15)
        self.assertEqual(info["worst_case"]["annulus_mean_sigma_xx_mpa"], "cand/radius_plus")

    def test_robust_evaluation_multipliers(self):
        constraints = {
            "end_mean_ux_mm": {"conservative_upper_bound": 0.002, "limit": 0.0025},
            "annulus_mean_sigma_xx_mpa": {"conservative_upper_bound": 10.0, "limit": 12.0},
        }
        result = robust_evaluation(
            constraints,
            {"end_mean_ux_mm": 1.2222, "annulus_mean_sigma_xx_mpa": 1.1},
        )
        self.assertTrue(result["feasible"])
        result = robust_evaluation(
            constraints,
            {"end_mean_ux_mm": 1.3, "annulus_mean_sigma_xx_mpa": 1.25},
        )
        self.assertFalse(result["feasible"])


class SearchSelectionTests(unittest.TestCase):
    def _record(self, radius, thickness, disp, stress):
        design = Design(radius, thickness)
        return {"status": "passed", "design": design.to_dict(),
                "targets": {"end_mean_ux_mm": disp, "annulus_mean_sigma_xx_mpa": stress}}

    def test_selects_lightest_robust_feasible(self):
        records = [
            self._record(4.0, 6.0, 0.0018, 10.0),   # heavier, feasible
            self._record(5.5, 4.0, 0.0019, 10.5),   # lighter, feasible
            self._record(3.0, 4.0, 0.003, 13.0),    # lightest overall, infeasible
        ]
        factors = {"end_mean_ux_mm": 1.2222, "annulus_mean_sigma_xx_mpa": 1.1}
        selected, feasible_exists = select_search_designs(records, factors, maximum=2)
        self.assertTrue(feasible_exists)
        self.assertEqual([(d.radius_mm, d.thickness_mm) for d in selected],
                         [(5.5, 4.0), (4.0, 6.0)])

    def test_fallback_to_closest_when_none_feasible(self):
        records = [
            self._record(4.0, 6.0, 0.0024, 11.5),
            self._record(5.0, 5.0, 0.0022, 11.0),
        ]
        factors = {"end_mean_ux_mm": 1.2222, "annulus_mean_sigma_xx_mpa": 1.1}
        selected, feasible_exists = select_search_designs(records, factors, maximum=1)
        self.assertFalse(feasible_exists)
        self.assertEqual((selected[0].radius_mm, selected[0].thickness_mm), (5.0, 5.0))


class KirschTests(unittest.TestCase):
    def test_thin_band_limit_is_far_field_stress(self):
        # At r=a the theta-averaged sigma_xx equals the far-field stress.
        value = kirsch_annulus_mean_sigma_xx(4.0, band_mm=0.01, far_field_mpa=10.0)
        self.assertAlmostEqual(value, 10.0, delta=0.15)

    def test_annulus_mean_identity_and_linearity(self):
        # The azimuthal mean of sigma_xx equals the far-field stress at every
        # radius (mean-stress identity), so the annulus mean is exactly S.
        value = kirsch_annulus_mean_sigma_xx(4.0, band_mm=2.0, far_field_mpa=10.0)
        doubled = kirsch_annulus_mean_sigma_xx(4.0, band_mm=2.0, far_field_mpa=20.0)
        self.assertAlmostEqual(doubled, 2 * value, places=9)
        self.assertAlmostEqual(value, 10.0, places=6)


if __name__ == "__main__":
    unittest.main()
