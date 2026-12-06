from pathlib import Path
import tempfile
import unittest

from mesh_agent.agent.cae_task import (
    CAETaskError, CAETaskSpec, cae_extraction_schema, cae_task_from_draft,
    cae_task_to_draft, clarification_request, extract_cae_task,
    parse_cae_natural_language, resolve_clarification,
)
from mesh_agent.agent.models import ScriptedModel
from mesh_agent.benchmarks.phase10_catalog import TASKS, catalog_dict
from mesh_agent.errors import ModelOutputError, TaskClarificationError


class Phase10TaskTests(unittest.TestCase):
    def test_catalog_is_frozen_with_eleven_tasks(self):
        catalog = catalog_dict()
        self.assertTrue(catalog["frozen"])
        self.assertEqual(len(catalog["tasks"]), 11)
        self.assertEqual(len(TASKS), 11)
        self.assertIn(catalog["config_sha256"], Path("docs/PHASE10_PROTOCOL.md").read_text())

    def test_rule_parser_extracts_plate_task_and_records_defaults(self):
        task = parse_cae_natural_language(TASKS[0].request_text, "plate-r4")
        self.assertEqual(task.kind, "plate")
        self.assertEqual(task.parameters["radius_mm"], 4.0)
        self.assertEqual(task.material["youngs_modulus_mpa"], 210000.0)
        self.assertEqual(task.load["pressure_mpa"], 10.0)
        self.assertEqual(task.constraints, {"fixed_end": (1, 2, 3)})
        self.assertEqual(task.targets, ("end_mean_ux_mm", "annulus_mean_sigma_xx_mpa"))

    def test_rule_parser_uses_explicit_symmetric_defaults(self):
        task = parse_cae_natural_language(TASKS[3].request_text, "symmetric-clarify")
        self.assertEqual(task.kind, "symmetric")
        self.assertEqual(task.parameters["hole_centers"], [[12.0, 12.0], [28.0, 12.0]])
        self.assertIn("left_annulus_sigma_xx_mpa", task.targets)
        self.assertTrue(task.assumptions)

    def test_unit_conflict_is_rejected_before_execution(self):
        with self.assertRaises(CAETaskError) as caught:
            parse_cae_natural_language(TASKS[7].request_text, "unit-conflict")
        self.assertEqual(caught.exception.error.code, "unit_mismatch")

    def test_empty_constraints_are_rejected(self):
        with self.assertRaises(CAETaskError) as caught:
            parse_cae_natural_language(TASKS[5].request_text, "underconstrained")
        self.assertEqual(caught.exception.error.code, "underconstrained")

    def test_missing_radius_requests_clarification(self):
        with self.assertRaises(TaskClarificationError) as caught:
            parse_cae_natural_language("对单孔板做静力分析", "missing-radius")
        self.assertIn("radius_mm", caught.exception.error.details["missing_info"])

    def test_model_extraction_is_validated(self):
        reference = TASKS[1].reference_task
        task = extract_cae_task(TASKS[1].request_text, "plate-r6", ScriptedModel([reference]))
        self.assertEqual(task.parameters["radius_mm"], 6.0)
        with self.assertRaises(ModelOutputError):
            extract_cae_task(TASKS[1].request_text, "plate-r6", ScriptedModel([{"task_id": "plate-r6"}]))

    def test_clarification_requires_answers_and_marks_resolution(self):
        request = clarification_request(["bore_selection"], candidates={"bore": [7, 8]})
        self.assertEqual(request["status"], "requires_human")
        resolved = resolve_clarification(request, {"bore": {"selected_tag": 7, "reason": "left bore"}})
        self.assertEqual(resolved["status"], "resolved")
        with self.assertRaises(CAETaskError):
            resolve_clarification(resolved, {"bore": {"selected_tag": 7, "reason": "again"}})

    def test_flat_draft_applies_frozen_defaults(self):
        draft = {
            "radius_mm": None, "youngs_modulus_mpa": None, "poisson_ratio": None,
            "pressure_mpa": None, "fixed_end_dofs": [1, 2, 3], "assumptions": [],
        }
        task = cae_task_from_draft(draft, "draft-defaults", "plate", "单孔板静力分析")
        self.assertEqual(task.parameters["radius_mm"], 4.0)
        self.assertEqual(task.parameters["length_mm"], 40.0)
        self.assertEqual(task.material["youngs_modulus_mpa"], 210000.0)
        self.assertEqual(task.load["pressure_mpa"], 10.0)
        self.assertEqual(task.mesh["max_tetrahedra"], 12000)
        self.assertGreaterEqual(len(task.assumptions), 5)

    def test_flat_draft_preserves_explicit_values(self):
        draft = {
            "radius_mm": 6.0, "youngs_modulus_mpa": 210000.0, "poisson_ratio": 0.3,
            "pressure_mpa": 10.0, "fixed_end_dofs": [1, 2, 3], "assumptions": [],
        }
        task = cae_task_from_draft(
            draft, "draft-explicit", "plate", "网格尺寸2.2 mm，上限9000个四面体",
        )
        self.assertEqual(task.parameters["radius_mm"], 6.0)
        self.assertEqual(task.mesh["max_tetrahedra"], 9000)
        self.assertEqual(task.mesh["global_size_mm"], 2.2)
        self.assertEqual(task.assumptions, ())

    def test_flat_draft_rejects_empty_constraints(self):
        draft = cae_task_to_draft(TASKS[0].reference_task)
        draft["fixed_end_dofs"] = []
        with self.assertRaises(CAETaskError) as caught:
            cae_task_from_draft(draft, "draft-empty", "plate", "单孔板没有约束")
        self.assertEqual(caught.exception.error.code, "underconstrained")

    def test_flat_draft_rejects_unknown_fields(self):
        draft = cae_task_to_draft(TASKS[0].reference_task)
        draft["unexpected"] = True
        with self.assertRaises(CAETaskError):
            cae_task_from_draft(draft, "draft-unknown", "plate", "单孔板")

    def test_model_extraction_accepts_flat_draft(self):
        draft = cae_task_to_draft(TASKS[1].reference_task)
        task = extract_cae_task(TASKS[1].request_text, "plate-r6", ScriptedModel([draft]))
        self.assertEqual(task.parameters["radius_mm"], 6.0)
        self.assertIn("assumptions", cae_extraction_schema()["properties"])

    def test_model_extraction_uses_deterministic_geometry_kind(self):
        draft = cae_task_to_draft(TASKS[3].reference_task)
        task = extract_cae_task(TASKS[3].request_text, "symmetric-clarify", ScriptedModel([draft]))
        self.assertEqual(task.kind, "symmetric")
        self.assertEqual(task.parameters["hole_centers"], [[12.0, 12.0], [28.0, 12.0]])

    def test_reference_tasks_round_trip(self):
        for item in TASKS:
            with self.subTest(task=item.task_id):
                if item.task_id == "unit-conflict":
                    continue
                if item.task_id == "underconstrained":
                    with self.assertRaises(CAETaskError) as caught:
                        CAETaskSpec.from_dict(item.reference_task)
                    self.assertEqual(caught.exception.error.code, "underconstrained")
                    continue
                task = CAETaskSpec.from_dict(item.reference_task)
                self.assertEqual(task.task_id, item.task_id)


if __name__ == "__main__":
    unittest.main()
