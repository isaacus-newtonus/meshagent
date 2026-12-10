from pathlib import Path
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

    def test_v2_config_rule_and_cases(self):
        root = Path(__file__).resolve().parents[1]
        config = load_config(root / "configs" / "phase11_cap_validation_v2.json")
        self.assertEqual(config["version"], "v2")
        cases = {case["case"] for case in config["cases"]}
        self.assertEqual(cases, {"plate-r3.5", "plate-r4", "plate-r5.5", "plate-r6"})
        table = config["rule_under_test"]["table"]
        for case, radius in (("plate-r3.5", 3.5), ("plate-r4", 4.0),
                             ("plate-r5.5", 5.5), ("plate-r6", 6.0)):
            # Executed rule is the config table, equal to clip(5/r, 1.0, 1.25)
            # at these radii (see erratum in the validation report).
            expected = min(1.25, max(1.0, 5.0 / radius))
            self.assertEqual(table[case], expected, case)


if __name__ == "__main__":
    unittest.main()
