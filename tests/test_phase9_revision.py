"""Regression checks for Phase 9 CAD revision and semantic rebinding."""

import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from mesh_agent.geometry3d import analyze_step
from mesh_agent.physics.calculix import find_ccx
from mesh_agent.physics.static_milestone import digest
from mesh_agent.physics.static_revision import (
    AmbiguousRegionError, PlateTemplate, REGIONS, RigidFrame, analysis_task,
    bind_template, clarification_request,
    _merge_split_local_step, downstream_artifacts, export_merged_face_step,
    export_split_face_step, export_transformed_step, reexport_step,
    resolve_clarification, resolve_load, run, run_symmetric_probe,
)

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "artifacts/phase8/v1"
try:
    CCX = find_ccx()
except FileNotFoundError:
    CCX = None


class Phase9UnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.analysis = analyze_step(ARCHIVE / "plate-r4/geometry.step")

    def test_template_domain_and_task_contract(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            PlateTemplate(1.0).validate()
        with self.assertRaisesRegex(ValueError, "frozen 40 x 24 x 6"):
            PlateTemplate(4.0, length_mm=50.0).validate()
        task = analysis_task(PlateTemplate(4.0), "constant_force")
        self.assertEqual(task["constraints"]["fixed_end"], [1, 2, 3])
        self.assertEqual(task["load"]["policy"], "constant_force")
        self.assertEqual(set(task["targets"]), {"end_mean_ux_mm", "annulus_mean_sigma_xx_mpa"})

    def test_rigid_frame_validation(self):
        with self.assertRaisesRegex(ValueError, "orthonormal"):
            RigidFrame(rotation=((2.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))).validate()
        frame = RigidFrame.from_axis_angle([1.0, 2.0, 3.0], 35.0, [80.0, -40.0, 25.0])
        frame.validate()
        self.assertFalse(np.allclose(frame.matrix(), np.eye(3)))

    def test_transformed_step_rebinds_by_world_frame(self):
        frame = RigidFrame.from_axis_angle([1.0, 2.0, 3.0], 35.0, [80.0, -40.0, 25.0])
        template = PlateTemplate(4.0, frame=frame)
        with TemporaryDirectory() as directory:
            step = export_transformed_step(Path(directory) / "geometry.step", template)
            analysis = analyze_step(step)
            binding = bind_template(analysis, template)
        self.assertTrue(binding["coverage"]["complete"])
        self.assertEqual(binding["coordinate_frame"], frame.to_dict())
        self.assertFalse(np.allclose(binding["regions"]["load_end"]["normal"], [1.0, 0.0, 0.0]))
        with self.assertRaisesRegex(ValueError, "Missing semantic region"):
            bind_template(analysis, PlateTemplate(4.0))

    def test_split_load_end_rebinds_as_one_to_many(self):
        template = PlateTemplate(4.0)
        with TemporaryDirectory() as directory:
            step = export_split_face_step(Path(directory) / "geometry.step", template)
            analysis = analyze_step(step)
            binding = bind_template(analysis, template)
        load_end = binding["regions"]["load_end"]
        self.assertEqual(load_end["mapping_type"], "one_to_many")
        self.assertEqual(len(load_end["selected_tags"]), 2)
        self.assertAlmostEqual(load_end["cad_area_mm2"], 144.0)
        self.assertEqual(binding["coverage"]["mapped_face_count"], 8)

        invalid = copy.deepcopy(analysis)
        duplicate = next(s for s in invalid["surfaces"] if s["tag"] == load_end["selected_tags"][0])
        invalid["surfaces"].append({**duplicate, "tag": 999})
        with self.assertRaisesRegex(ValueError, "Ambiguous semantic region load_end"):
            bind_template(invalid, template)

    def test_ambiguous_region_requires_structured_clarification(self):
        ambiguous = copy.deepcopy(self.analysis)
        cylinder = next(s for s in ambiguous["surfaces"] if s["type"] == "Cylinder")
        ambiguous["surfaces"].append({**cylinder, "tag": 999})
        with self.assertRaises(AmbiguousRegionError) as caught:
            bind_template(ambiguous, PlateTemplate(4.0))
        request = clarification_request(caught.exception)
        self.assertEqual(request["status"], "requires_human")
        self.assertEqual(len(request["candidate_tags"]), 2)
        resolved = resolve_clarification(request, request["candidate_tags"][0], "human choice")
        self.assertEqual(resolved["status"], "resolved")
        with self.assertRaisesRegex(ValueError, "not a valid candidate"):
            resolve_clarification(request, 12345, "human choice")
        with self.assertRaisesRegex(ValueError, "reason is required"):
            resolve_clarification(request, request["candidate_tags"][0], "")

    def test_symmetric_probe_detects_and_resolves_candidates(self):
        with TemporaryDirectory() as directory:
            report = run_symmetric_probe(Path(directory) / "probe")
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["request"]["status"], "requires_human")
        self.assertEqual(len(report["request"]["candidate_tags"]), 2)
        self.assertEqual(report["resolution"]["status"], "resolved")
        self.assertIn(report["resolution"]["selected_tag"], report["request"]["candidate_tags"])

    def test_merge_load_end_restores_single_face(self):
        frame = RigidFrame.from_axis_angle([1.0, 2.0, 3.0], 35.0, [80.0, -40.0, 25.0])
        template = PlateTemplate(4.0, frame=frame)
        with TemporaryDirectory() as directory:
            step, evidence = export_merged_face_step(Path(directory) / "geometry.step", template)
            analysis = analyze_step(step)
            binding = bind_template(analysis, template)
        self.assertEqual(evidence["source_face_count"], 8)
        self.assertEqual(evidence["output_face_count"], 7)
        self.assertAlmostEqual(evidence["merged_area_mm2"], 144.0)
        self.assertEqual(binding["regions"]["load_end"]["mapping_type"], "one_to_one")
        self.assertEqual(binding["coverage"]["mapped_face_count"], 7)
        self.assertEqual(binding["coordinate_frame"], frame.to_dict())

    def test_merge_rejects_unsplit_geometry(self):
        template = PlateTemplate(4.0)
        with TemporaryDirectory() as directory:
            source = export_transformed_step(Path(directory) / "source.step", template)
            with self.assertRaisesRegex(ValueError, "exactly two split load_end faces"):
                _merge_split_local_step(source, Path(directory) / "merged.step", template)

    def test_external_reexport_preserves_split_and_frame(self):
        frame = RigidFrame.from_axis_angle([1.0, 2.0, 3.0], 35.0, [80.0, -40.0, 25.0])
        template = PlateTemplate(4.0, frame=frame)
        with TemporaryDirectory() as directory:
            source = export_split_face_step(Path(directory) / "source.step", template)
            output = Path(directory) / "reexport.step"
            provenance = reexport_step(source, output)
            source_hash = digest(source)
            output_hash = digest(output)
            analysis = analyze_step(output)
            binding = bind_template(analysis, template)
        self.assertEqual(provenance["type"], "external_step")
        self.assertEqual(provenance["operations"], ["import_step", "reexport_step"])
        self.assertEqual(provenance["source_sha256"], source_hash)
        self.assertEqual(provenance["output_sha256"], output_hash)
        self.assertEqual(binding["regions"]["load_end"]["mapping_type"], "one_to_many")
        self.assertEqual(binding["coordinate_frame"], frame.to_dict())

    def test_semantic_binding_covers_each_face_once(self):
        binding = bind_template(self.analysis, PlateTemplate(4.0))
        self.assertTrue(binding["coverage"]["complete"])
        self.assertEqual(set(binding["regions"]), set(REGIONS))
        self.assertEqual(binding["regions"]["fixed_end"]["normal"], [-1.0, 0.0, 0.0])
        self.assertEqual(binding["regions"]["load_end"]["normal"], [1.0, 0.0, 0.0])
        self.assertIsNone(binding["regions"]["bore"]["normal"])
        self.assertEqual(binding["regions"]["bore"]["cylinder_axis"], [0.0, 0.0, 1.0])

    def test_missing_ambiguous_and_wrong_geometry_are_rejected(self):
        template = PlateTemplate(4.0)
        missing = copy.deepcopy(self.analysis)
        missing["surfaces"] = [s for s in missing["surfaces"] if s["type"] != "Cylinder"]
        with self.assertRaisesRegex(ValueError, "Missing semantic region: bore"):
            bind_template(missing, template)

        ambiguous = copy.deepcopy(self.analysis)
        cylinder = next(s for s in ambiguous["surfaces"] if s["type"] == "Cylinder")
        ambiguous["surfaces"].append({**cylinder, "tag": 999})
        with self.assertRaisesRegex(ValueError, "Ambiguous semantic region bore"):
            bind_template(ambiguous, template)

        with self.assertRaisesRegex(ValueError, "Missing semantic region|Ambiguous semantic region"):
            bind_template(self.analysis, PlateTemplate(5.0))

    def test_load_policy_resolution(self):
        pressure = resolve_load(100.0, "constant_pressure")
        force = resolve_load(200.0, "constant_force")
        self.assertAlmostEqual(pressure["force_n"], 1000.0)
        self.assertAlmostEqual(force["force_n"], 1440.0)
        self.assertAlmostEqual(force["pressure_mpa"], 7.2)

    def test_dependency_invalidation(self):
        manifest = {"dependencies": {
            "geometry": {"design"}, "cad_binding": {"design", "geometry"},
            "mesh": {"geometry", "cad_binding"},
            "scikit_result": {"mesh", "task"},
        }}
        self.assertEqual(downstream_artifacts(manifest, "geometry"),
                         ["cad_binding", "mesh", "scikit_result"])
        self.assertEqual(downstream_artifacts(manifest, "task"), ["scikit_result"])


@unittest.skipIf(CCX is None, "CalculiX ccx executable is not installed")
class Phase9IntegrationTests(unittest.TestCase):
    def test_two_revisions_run_rebind_and_compare(self):
        frame = RigidFrame.from_axis_angle([1.0, 2.0, 3.0], 35.0, [80.0, -40.0, 25.0])
        with TemporaryDirectory() as directory:
            source = export_split_face_step(
                Path(directory) / "external-source.step",
                PlateTemplate(6.0, frame=frame),
            )
            report = run(Path(directory) / "phase9", executable=CCX, after_frame=frame,
                         after_source_step=source)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["summary"]["design_versions"], 2)
        self.assertTrue(report["summary"]["all_expected_failures_observed"])
        self.assertEqual(report["summary"]["clarification_cases"], 1)
        self.assertEqual(report["clarification"]["resolution"]["status"], "resolved")
        self.assertTrue(report["comparison"]["coordinate_frame_changed"])
        self.assertEqual(report["negative"]["wrong_frame"]["status"], "passed")
        self.assertEqual(report["negative"]["invalid_split"]["status"], "passed")
        self.assertEqual(report["negative"]["external_source_mismatch"]["status"], "passed")
        self.assertEqual(report["after"]["geometry_source"]["type"], "external_step")
        self.assertTrue(report["comparison"]["external_source_changed"])
        self.assertEqual(report["after"]["binding_summary"]["load_end"]["mapping_type"], "one_to_many")
        self.assertEqual(report["comparison"]["mapping_delta"]["load_end"]["after_faces"], 2)
        self.assertGreater(report["comparison"]["target_delta"]["scikit_result"]
                           ["end_mean_ux_mm"]["relative_change"], 0.0)

    def test_face_merge_run_rebinds_and_solves(self):
        frame = RigidFrame.from_axis_angle([1.0, 2.0, 3.0], 35.0, [80.0, -40.0, 25.0])
        with TemporaryDirectory() as directory:
            report = run(Path(directory) / "phase9", executable=CCX, after_frame=frame,
                         after_merge_region="load_end")
        self.assertEqual(report["status"], "passed")
        self.assertTrue(report["comparison"]["face_merge_changed"])
        self.assertEqual(report["after"]["geometry_source"]["merge"]["operation"],
                         "merge_coplanar_load_end")
        self.assertEqual(report["after"]["binding_summary"]["load_end"]["mapping_type"], "one_to_one")
        self.assertGreater(report["comparison"]["target_delta"]["scikit_result"]
                           ["end_mean_ux_mm"]["relative_change"], 0.0)


if __name__ == "__main__":
    unittest.main()
