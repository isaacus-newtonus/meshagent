import unittest

from mesh_agent.physics.phase11_cap_validation import load_config
from mesh_agent.physics.phase11_wp4 import case_radius


class CaseRadiusTests(unittest.TestCase):
    def test_radius_parsing_generalizes(self):
        self.assertEqual(case_radius("plate-r3"), 3.0)
        self.assertEqual(case_radius("plate-r4"), 4.0)
        self.assertEqual(case_radius("plate-r5"), 5.0)
        self.assertEqual(case_radius("plate-r6"), 6.0)
        self.assertEqual(case_radius("symmetric-r4"), 4.0)

    def test_unknown_case_rejected(self):
        with self.assertRaises(ValueError):
            case_radius("plate-x")


class CapValidationConfigTests(unittest.TestCase):
    def test_registered_config_loads(self):
        config = load_config()
        self.assertEqual(config["arms"]["repeats"], 3)
        self.assertEqual(config["rule_under_test"]["table"]["plate-r5"], 1.0)


if __name__ == "__main__":
    unittest.main()
