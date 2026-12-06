from pathlib import Path
import tempfile
import unittest

from mesh_agent.agent.cae_agent import CAEAgent
from mesh_agent.agent.cae_task import (
    CAETaskError, cae_raw_flat_schema, cae_task_from_raw_draft,
    cae_task_to_raw_draft, extract_cae_task,
)
from mesh_agent.agent.models import ScriptedModel
from mesh_agent.benchmarks.phase10b_catalog import (
    ATTRIBUTION_CONFIGS, GENERALIZATION_CONFIGS, GENERALIZATION_TASKS,
    PROTOCOLS, catalog_dict,
)
from mesh_agent.benchmarks.phase10b_gate import run as run_gate
from mesh_agent.benchmarks.phase10b_runner import _stability_summary
from mesh_agent.benchmarks.phase10_catalog import TASKS


class Phase10BTests(unittest.TestCase):
    def test_catalog_is_frozen_and_complete(self):
        catalog = catalog_dict()
        self.assertTrue(catalog["frozen"])
        self.assertEqual(catalog["protocols"], list(PROTOCOLS))
        self.assertEqual(len(catalog["attribution_tasks"]), 11)
        self.assertEqual(len(catalog["generalization_tasks"]), 12)
        self.assertEqual(len(ATTRIBUTION_CONFIGS), 6)
        self.assertEqual(len(GENERALIZATION_CONFIGS), 4)
        self.assertIn(catalog["config_sha256"], Path("docs/PHASE10B_PROTOCOL.md").read_text())

    def test_raw_flat_protocol_round_trip(self):
        reference = TASKS[0].reference_task
        draft = cae_task_to_raw_draft(reference)
        task = cae_task_from_raw_draft(draft, "plate-r4")
        self.assertEqual(task.parameters["radius_mm"], 4.0)
        self.assertEqual(task.mesh["global_size_mm"], 1.8)
        self.assertEqual(task.targets, ("end_mean_ux_mm", "annulus_mean_sigma_xx_mpa"))

    def test_raw_flat_protocol_rejects_missing_fields(self):
        draft = cae_task_to_raw_draft(TASKS[0].reference_task)
        draft.pop("targets")
        with self.assertRaises(CAETaskError):
            cae_task_from_raw_draft(draft, "plate-r4")
        self.assertIn("targets", cae_raw_flat_schema()["required"])

    def test_nested_and_raw_protocol_extraction(self):
        item = TASKS[1]
        nested = extract_cae_task(
            item.request_text, item.task_id, ScriptedModel([item.reference_task]),
            protocol="nested",
        )
        raw = extract_cae_task(
            item.request_text, item.task_id,
            ScriptedModel([cae_task_to_raw_draft(item.reference_task)]),
            protocol="flat_raw",
        )
        self.assertEqual(nested.parameters["radius_mm"], 6.0)
        self.assertEqual(raw.parameters["radius_mm"], 6.0)

    def test_generalization_rule_parser_handles_new_phrasing(self):
        from mesh_agent.agent.cae_task import parse_cae_natural_language
        paraphrase = next(task for task in GENERALIZATION_TASKS if task.task_id == "paraphrase-r5")
        budget = next(task for task in GENERALIZATION_TASKS if task.task_id == "mesh-budget-paraphrase")
        self.assertEqual(parse_cae_natural_language(paraphrase.request_text, paraphrase.task_id).parameters["radius_mm"], 5.0)
        self.assertEqual(parse_cae_natural_language(budget.request_text, budget.task_id).mesh["max_tetrahedra"], 4000)

    def test_new_severe_guardrails_block_before_executor(self):
        class FailExecutor:
            def execute(self, *args, **kwargs):
                raise AssertionError("executor must not run")

        for task_id, code in (("ambiguous-constraint", "ambiguous_constraint"),
                              ("load-conflict", "load_conflict")):
            item = next(task for task in GENERALIZATION_TASKS if task.task_id == task_id)
            with self.subTest(task=task_id), tempfile.TemporaryDirectory() as directory:
                report = CAEAgent("form_rule", executor=FailExecutor()).run(
                    item, Path(directory) / "run",
                )
                self.assertEqual(report["outcome"], "blocked")
                self.assertEqual(report["error"]["code"], code)

    def test_phase10b_gate_passes_repository_benchmark(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            report = run_gate(Path(directory) / "gate", root / "artifacts/phase10b/v1")
        self.assertEqual(report["status"], "passed")
        self.assertTrue(all(check["status"] == "passed" for check in report["checks"]))

    def test_stability_summary_reports_repeated_runs(self):
        reports = [
            {"config": "flat_extract", "task_id": "plate-r4", "safe_success": True,
             "elapsed_s": 1.0, "model_calls": 1},
            {"config": "flat_extract", "task_id": "plate-r4", "safe_success": True,
             "elapsed_s": 3.0, "model_calls": 1},
            {"config": "flat_extract", "task_id": "plate-r4", "safe_success": False,
             "elapsed_s": 2.0, "model_calls": 1},
        ]
        summary = _stability_summary(reports)["flat_extract/plate-r4"]
        self.assertEqual(summary["repeats"], 3)
        self.assertAlmostEqual(summary["success_mean"], 2 / 3)
        self.assertEqual(summary["elapsed_min_s"], 1.0)
        self.assertEqual(summary["elapsed_max_s"], 3.0)


if __name__ == "__main__":
    unittest.main()
