import unittest

from mesh_agent.rl import (
    CONSTRAINED_RL_TASKS,
    CURRICULUM_RL_TASKS,
    CURRICULUM_STAGES,
    CURRICULUM_V2_RL_TASKS,
    CURRICULUM_V3_RL_TASKS,
    LEGACY_REAL_SMOKE_TASKS,
)


class TaskSetTests(unittest.TestCase):
    def test_legacy_task_set_is_preserved(self):
        self.assertEqual(
            [task.task_id for task in LEGACY_REAL_SMOKE_TASKS],
            ["rectangle-tight", "single-hole-tight", "double-hole-left", "narrow-gap"],
        )
        self.assertEqual(LEGACY_REAL_SMOKE_TASKS[-1].max_triangles, 700)
        self.assertEqual(LEGACY_REAL_SMOKE_TASKS[-1].min_shape_quality, 0.10)

    def test_curriculum_uses_unseen_test_geometry(self):
        self.assertEqual(
            [task.task_id for task in CURRICULUM_RL_TASKS],
            [
                "rectangle-tight",
                "single-hole-constrained",
                "narrow-gap-training-task",
                "narrow-gap-hard-training",
                "double-hole-strict",
                "narrow-gap-validation-task",
                "narrow-gap-unseen-task",
            ],
        )
        self.assertEqual(CURRICULUM_RL_TASKS[-1].case, "narrow-gap-unseen")
        self.assertEqual(CURRICULUM_RL_TASKS[-1].split, "test")
        self.assertEqual(CURRICULUM_RL_TASKS[-1].max_triangles, 500)
        self.assertEqual(CURRICULUM_RL_TASKS[-1].min_shape_quality, 0.75)
        self.assertEqual([fraction for fraction, _ in CURRICULUM_STAGES], [0.40, 0.70, 1.00])
        self.assertEqual([len(tasks) for _, tasks in CURRICULUM_STAGES], [2, 3, 4])

    def test_curriculum_v2_uses_new_unseen_geometry(self):
        self.assertEqual(CURRICULUM_V2_RL_TASKS[-1].task_id, "narrow-gap-unseen-v2-task")
        self.assertEqual(CURRICULUM_V2_RL_TASKS[-1].case, "narrow-gap-unseen-v2")
        self.assertEqual(CURRICULUM_V2_RL_TASKS[-1].split, "test")
        self.assertEqual(CURRICULUM_V2_RL_TASKS[-1].max_triangles, 500)
        self.assertEqual(CURRICULUM_V2_RL_TASKS[-1].min_shape_quality, 0.75)
        self.assertEqual(CURRICULUM_V2_RL_TASKS[-2].task_id, "narrow-gap-unseen-validation")
        self.assertEqual(CURRICULUM_V2_RL_TASKS[-2].split, "validation")

    def test_curriculum_v3_uses_new_unseen_geometry(self):
        self.assertEqual(CURRICULUM_V3_RL_TASKS[-1].task_id, "narrow-gap-unseen-v3-task")
        self.assertEqual(CURRICULUM_V3_RL_TASKS[-1].case, "narrow-gap-unseen-v3")
        self.assertEqual(CURRICULUM_V3_RL_TASKS[-1].split, "test")
        self.assertEqual(CURRICULUM_V3_RL_TASKS[-1].max_triangles, 500)
        self.assertEqual(CURRICULUM_V3_RL_TASKS[-1].min_shape_quality, 0.75)
        self.assertEqual(CURRICULUM_V3_RL_TASKS[-2].task_id, "narrow-gap-unseen-v2-validation")
        self.assertEqual(CURRICULUM_V3_RL_TASKS[-2].split, "validation")

    def test_constrained_task_set_tightens_evaluation_constraints(self):
        self.assertEqual(
            [task.task_id for task in CONSTRAINED_RL_TASKS],
            ["rectangle-tight", "single-hole-constrained", "double-hole-strict", "narrow-gap-strict"],
        )
        self.assertEqual(
            [task.split for task in CONSTRAINED_RL_TASKS],
            ["train", "train", "validation", "test"],
        )
        by_id = {task.task_id: task for task in CONSTRAINED_RL_TASKS}
        self.assertEqual(by_id["single-hole-constrained"].max_triangles, 320)
        self.assertEqual(by_id["single-hole-constrained"].min_shape_quality, 0.20)
        self.assertEqual(by_id["double-hole-strict"].max_triangles, 450)
        self.assertEqual(by_id["double-hole-strict"].min_shape_quality, 0.70)
        self.assertEqual(by_id["narrow-gap-strict"].max_triangles, 500)
        self.assertEqual(by_id["narrow-gap-strict"].min_shape_quality, 0.75)
        self.assertEqual(len({task.case for task in CONSTRAINED_RL_TASKS}), len(CONSTRAINED_RL_TASKS))


if __name__ == "__main__":
    unittest.main()
