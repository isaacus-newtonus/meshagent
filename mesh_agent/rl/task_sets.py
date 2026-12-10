"""Versioned task sets for mesh reinforcement-learning experiments."""

from ..benchmarks.catalog import BENCHMARK_TASKS, BenchmarkTask


LEGACY_REAL_SMOKE_TASKS = tuple(
    task for task in BENCHMARK_TASKS
    if task.task_id in {"rectangle-tight", "single-hole-tight", "double-hole-left", "narrow-gap"}
)

CONSTRAINED_RL_TASKS = (
    next(task for task in BENCHMARK_TASKS if task.task_id == "rectangle-tight"),
    BenchmarkTask("single-hole-constrained", "single-hole", None, "train", "tight", 320, 0.20),
    BenchmarkTask("double-hole-strict", "double-hole", "left", "validation", "hard", 450, 0.70),
    BenchmarkTask("narrow-gap-strict", "narrow-gap", None, "test", "hard", 500, 0.75),
)

BASE_CURRICULUM_TRAIN_TASKS = (
    next(task for task in BENCHMARK_TASKS if task.task_id == "rectangle-tight"),
    BenchmarkTask("single-hole-constrained", "single-hole", None, "train", "tight", 320, 0.20),
)
NARROW_GAP_TRAINING_TASK = BenchmarkTask(
    "narrow-gap-training-task", "narrow-gap-training", None, "train", "medium", 450, 0.65
)
NARROW_GAP_HARD_TRAINING_TASK = BenchmarkTask(
    "narrow-gap-hard-training", "narrow-gap", None, "train", "hard", 500, 0.75
)
CURRICULUM_TRAIN_TASKS = BASE_CURRICULUM_TRAIN_TASKS + (
    NARROW_GAP_TRAINING_TASK,
    NARROW_GAP_HARD_TRAINING_TASK,
)
CURRICULUM_RL_TASKS = CURRICULUM_TRAIN_TASKS + (
    next(task for task in CONSTRAINED_RL_TASKS if task.task_id == "double-hole-strict"),
    BenchmarkTask("narrow-gap-validation-task", "narrow-gap-validation", None, "validation", "hard", 500, 0.75),
    BenchmarkTask("narrow-gap-unseen-task", "narrow-gap-unseen", None, "test", "hard", 500, 0.75),
)
CURRICULUM_STAGES = (
    (0.40, BASE_CURRICULUM_TRAIN_TASKS),
    (0.70, BASE_CURRICULUM_TRAIN_TASKS + (NARROW_GAP_TRAINING_TASK,)),
    (1.00, CURRICULUM_TRAIN_TASKS),
)

CURRICULUM_V2_RL_TASKS = CURRICULUM_TRAIN_TASKS + (
    next(task for task in CONSTRAINED_RL_TASKS if task.task_id == "double-hole-strict"),
    BenchmarkTask("narrow-gap-validation-task", "narrow-gap-validation", None, "validation", "hard", 500, 0.75),
    BenchmarkTask("narrow-gap-unseen-validation", "narrow-gap-unseen", None, "validation", "hard", 500, 0.75),
    BenchmarkTask("narrow-gap-unseen-v2-task", "narrow-gap-unseen-v2", None, "test", "hard", 500, 0.75),
)

# Decisive transfer family (configs/rl/transfer_protocol.json): three-hole
# topology never used in RL training. Thresholds frozen from the feasibility
# pilot (expert + grid enumeration only, before any RL evaluation).
TRIPLE_HOLE_TRANSFER_TASKS = (
    BenchmarkTask("triple-hole-aligned-transfer", "triple-hole-aligned", None, "test", "hard", 700, 0.65),
    BenchmarkTask("triple-hole-staggered-transfer", "triple-hole-staggered", None, "test", "hard", 700, 0.65),
    BenchmarkTask("triple-hole-mixed-transfer", "triple-hole-mixed", None, "test", "hard", 700, 0.65),
)

CURRICULUM_V3_RL_TASKS = CURRICULUM_TRAIN_TASKS + (
    next(task for task in CONSTRAINED_RL_TASKS if task.task_id == "double-hole-strict"),
    BenchmarkTask("narrow-gap-validation-task", "narrow-gap-validation", None, "validation", "hard", 500, 0.75),
    BenchmarkTask("narrow-gap-unseen-validation", "narrow-gap-unseen", None, "validation", "hard", 500, 0.75),
    BenchmarkTask("narrow-gap-unseen-v2-validation", "narrow-gap-unseen-v2", None, "validation", "hard", 500, 0.75),
    BenchmarkTask("narrow-gap-unseen-v3-task", "narrow-gap-unseen-v3", None, "test", "hard", 500, 0.75),
)


def tasks_by_split(tasks, split: str):
    return tuple(task for task in tasks if task.split == split)
