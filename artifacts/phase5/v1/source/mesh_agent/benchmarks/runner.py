"""Run frozen baselines and build a traceable Phase 4 dataset."""

from dataclasses import dataclass
import json
from pathlib import Path
import time

from ..runtime import replay_trajectory
from ..runtime.files import atomic_write_json
from ..schemas import GeometrySpec
from ..tools import build_default_registry
from .baselines import BASELINES, BaselineResult
from .catalog import BenchmarkCatalog, BenchmarkTask
from .metrics import parameter_response, repeatability, summarize_results


@dataclass(frozen=True)
class BenchmarkRunConfig:
    baselines: tuple[str, ...] = tuple(BASELINES)
    repeats: int = 2
    seed: int = 1

    def __post_init__(self):
        if not self.baselines or any(name not in BASELINES for name in self.baselines):
            raise ValueError("Unknown baseline in benchmark configuration")
        if type(self.repeats) is not int or self.repeats <= 0:
            raise ValueError("repeats must be a positive integer")
        if type(self.seed) is not int:
            raise ValueError("seed must be an integer")

    def to_dict(self):
        return {"baselines": list(self.baselines), "repeats": self.repeats, "seed": self.seed,
                "max_generations": 3, "max_tool_calls": 40, "max_time_s": 120.0}


class BenchmarkRunner:
    def __init__(self, catalog: BenchmarkCatalog | None = None, config: BenchmarkRunConfig | None = None):
        self.catalog = catalog or BenchmarkCatalog()
        self.config = config or BenchmarkRunConfig()

    def _dataset_record(self, task: BenchmarkTask, result: BaselineResult, candidate, repeat: int,
                        output_root: Path):
        trajectory = Path(candidate.workspace) / "trajectory.jsonl"
        try:
            trajectory_path = str(trajectory.relative_to(output_root))
        except ValueError:
            trajectory_path = str(trajectory)
        return {
            "dataset_version": "v1.0",
            "task_id": task.task_id,
            "baseline": result.baseline,
            "repeat": repeat,
            "split": task.split,
            "difficulty": task.difficulty,
            "geometry_family": task.case,
            "candidate_index": candidate.index,
            "state": {
                "geometry_features": GeometrySpec.from_case(task.case).features,
                "task_constraints": task.to_task().constraints.to_dict(),
                "remaining_generations": max(0, 3 - candidate.index + 1),
            },
            "action": candidate.constraints,
            "feedback": {"status": candidate.status, "metrics": candidate.metrics,
                         "failures": candidate.failures},
            "next_state": {"constraints": candidate.constraints,
                           "remaining_generations": max(0, 3 - candidate.index)},
            "termination_reason": "passed" if candidate.status == "passed" else (
                candidate.failures[0] if candidate.failures else "unknown"),
            "cost": {"generations": candidate.generations, "tool_calls": candidate.tool_calls,
                     "elapsed_s": candidate.elapsed_s, "model_calls": result.model_calls,
                     "model_cost": result.model_cost},
            "config_hash": result.config_hash,
            "trajectory_path": trajectory_path,
        }

    def run(self, output_root: Path) -> dict:
        output_root = output_root.resolve()
        output_root.mkdir(parents=True)
        atomic_write_json(output_root / "catalog.json", self.catalog.to_dict())
        atomic_write_json(output_root / "run_config.json", self.config.to_dict())
        results: list[BaselineResult] = []
        dataset = []

        for repeat in range(1, self.config.repeats + 1):
            for baseline_name in self.config.baselines:
                for task in self.catalog.tasks:
                    workspace = output_root / "runs" / f"repeat-{repeat}" / baseline_name / task.task_id
                    started_cpu = time.process_time()
                    result = BASELINES[baseline_name]().run(task, workspace)
                    result.cpu_s = round(time.process_time() - started_cpu, 6)
                    results.append(result)
                    atomic_write_json(workspace / "benchmark_result.json", result.to_dict())
                    for candidate in result.candidates:
                        dataset.append(self._dataset_record(task, result, candidate, repeat, output_root))

        dataset_path = output_root / "datasets" / "trajectories.jsonl"
        dataset_path.parent.mkdir(parents=True, exist_ok=True)
        with dataset_path.open("w", encoding="utf-8") as stream:
            for record in dataset:
                stream.write(json.dumps(record, sort_keys=True, ensure_ascii=True, allow_nan=False))
                stream.write("\n")
        atomic_write_json(output_root / "datasets" / "benchmark_results.json",
                          [result.to_dict() for result in results])

        replay_summary = {"status": "not_run"}
        sample = next((result for result in results if result.status == "passed" and result.candidates), None)
        if sample is not None:
            candidate = sample.candidates[0]
            trajectory = Path(candidate.workspace) / "trajectory.jsonl"
            if trajectory.is_file():
                replay_root = output_root / "replay" / "sample"
                replay_root.mkdir(parents=True)
                replay_summary = replay_trajectory(trajectory, build_default_registry(), replay_root,
                                                   replay_log=replay_root / "replay.jsonl")

        summary = {
            "scope": "Phase 4 frozen planar benchmark",
            "status": "passed" if self.catalog.leakage_check()["passed"] else "failed",
            "catalog_sha256": self.catalog.config_hash(),
            "run_config": self.config.to_dict(),
            "metrics": summarize_results(results, self.catalog),
            "repeatability": repeatability(results),
            "parameter_response": parameter_response(results),
            "sampled_replay": replay_summary,
            "real_llm_only": "NOT RUN",
        }
        atomic_write_json(output_root / "summary.json", summary)
        return summary
