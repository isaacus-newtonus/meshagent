import unittest

from mesh_agent.errors import ValidationError
from mesh_agent.schemas import (
    MeshConstraints,
    MeshTaskSpec,
    constraints_schema,
    task_schema,
    tool_result_schema,
)


class Phase2SchemaTests(unittest.TestCase):
    def test_task_defaults_and_round_trip(self):
        task = MeshTaskSpec.from_dict({"task_id": "gap", "case": "narrow-gap"})
        self.assertEqual(task.constraints.local_size_mm, 0.20)
        self.assertEqual(MeshTaskSpec.from_dict(task.to_dict()), task)
        self.assertEqual(task_schema()["required"], ["task_id", "case"])

    def test_invalid_constraints_are_rejected(self):
        invalid = (
            {"global_size_mm": 0},
            {"local_size_mm": 4.0},
            {"algorithm": "unknown"},
            {"max_triangles": 0},
            {"min_shape_quality": 1.1},
            {"timeout_s": float("nan")},
            {"unknown": 1},
        )
        for values in invalid:
            with self.subTest(values=values), self.assertRaises(ValidationError):
                MeshConstraints.from_dict(values)

    def test_task_rejects_unknown_fields_and_bad_refinement(self):
        with self.assertRaises(ValidationError):
            MeshTaskSpec.from_dict({"task_id": "x", "case": "rectangle", "extra": 1})
        with self.assertRaises(ValidationError):
            MeshTaskSpec.from_dict({"task_id": "x", "case": "double-hole"})
        with self.assertRaises(ValidationError):
            MeshTaskSpec.from_dict({"task_id": "x", "case": "rectangle", "refine": "left"})

    def test_schema_documents_are_serializable(self):
        for schema in (constraints_schema(), task_schema(), tool_result_schema()):
            self.assertEqual(schema["type"], "object")


if __name__ == "__main__":
    unittest.main()
