import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "configs" / "phase11_cap_validation.json"


class CapProtocolConfigTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))

    def test_frozen_status_and_cases(self):
        self.assertIn("PRE-REGISTERED", self.config["status"])
        cases = {case["case"] for case in self.config["cases"]}
        self.assertEqual(
            cases, {"plate-r3", "plate-r4", "plate-r5", "plate-r6", "symmetric-r4"}
        )

    def test_rule_table_matches_step_definition(self):
        table = self.config["rule_under_test"]["table"]
        for case in self.config["cases"]:
            expected = 1.25 if case["radius_mm"] <= 4.5 else 1.0
            self.assertEqual(table[case["case"]], expected, case["case"])

    def test_symmetric_tolerance_keys(self):
        symmetric = next(c for c in self.config["cases"] if c["case"] == "symmetric-r4")
        self.assertEqual(
            set(symmetric["tolerances"]),
            {"end_mean_ux_mm", "left_annulus_sigma_xx_mpa", "right_annulus_sigma_xx_mpa"},
        )

    def test_gates_present(self):
        self.assertIn("primary_rule_gate_per_case", self.config["gates"])
        self.assertIn("rule_adoption", self.config["gates"])
        self.assertEqual(
            self.config["arms"]["adaptive_caps_single_hole_mm"], [1.0, 1.125, 1.25]
        )


if __name__ == "__main__":
    unittest.main()
