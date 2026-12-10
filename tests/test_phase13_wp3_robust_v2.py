import unittest

from mesh_agent.physics.phase13_wp3_robust_v2 import compose_factors, load_config


class RobustV2ConfigTests(unittest.TestCase):
    def test_config_frozen_cases(self):
        config = load_config()
        self.assertEqual(config["version"], "v2")
        names = [c["name"] for c in config["perturbations"]["material_load_cases"]]
        self.assertIn("worst_ET5", names)
        self.assertEqual(len(names), 8)

    def test_compose_factors_multiplies_groups(self):
        factors = compose_factors(
            {"end_mean_ux_mm": 1.105, "annulus_mean_sigma_xx_mpa": 1.05},
            {"end_mean_ux_mm": 1.011, "annulus_mean_sigma_xx_mpa": 1.013},
        )
        self.assertAlmostEqual(factors["end_mean_ux_mm"], 1.105 * 1.011, places=12)
        self.assertAlmostEqual(factors["annulus_mean_sigma_xx_mpa"], 1.05 * 1.013, places=12)


if __name__ == "__main__":
    unittest.main()
