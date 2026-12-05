"""Gymnasium-compatible, cached mesh decision environment."""

from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import time

import gymnasium as gym
import numpy as np

from ..benchmarks.catalog import BenchmarkTask
from ..schemas import GeometrySpec, MeshConstraints
from ..skills.meshing import GenerateValidatedMeshSkill


GLOBAL_GRID = (3.0, 3.5, 4.0, 4.5)
LOCAL_GRIDS = {
    "rectangle": (0.75, 1.0, 1.25),
    "single-hole": (0.60, 0.75, 0.90, 1.05),
    "double-hole": (0.60, 0.75, 0.90, 1.05),
    "l-shape": (0.45, 0.55, 0.65, 0.75),
    "narrow-gap": (0.16, 0.20, 0.24, 0.28),
}
ALGORITHMS = ("frontal-delaunay", "delaunay")
STATE_DIM = 26


class CachedSkillEvaluator:
    def __init__(self, workspace: Path):
        self.workspace = workspace.resolve()
        self.cache_path = self.workspace / "evaluation_cache.json"
        self.cache = {}
        if self.cache_path.is_file():
            for line in self.cache_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    record = json.loads(line)
                    self.cache[record["key"]] = record["result"]

    def _key(self, task: BenchmarkTask, constraints: dict):
        payload = json.dumps({"task": task.task_id, "global": constraints["global_size_mm"],
                              "local": constraints["local_size_mm"], "algorithm": constraints["algorithm"]},
                             sort_keys=True, separators=(",", ":"))
        return sha256(payload.encode("utf-8")).hexdigest()

    def evaluate(self, task: BenchmarkTask, constraints: dict) -> dict:
        key = self._key(task, constraints)
        if key in self.cache:
            return {**self.cache[key], "cache_hit": True, "actual_cost_s": 0.0}
        workspace = self.workspace / "candidates" / key
        started = time.monotonic()
        spec = replace(task.to_task(), constraints=MeshConstraints.from_dict(constraints))
        result = GenerateValidatedMeshSkill(max_attempts=1).run(spec, workspace)
        report = json.loads((workspace / "report.json").read_text(encoding="utf-8"))
        metrics = result.data.get("metrics")
        if not metrics:
            for attempt in reversed(report.get("attempts", [])):
                evaluation = attempt.get("evaluation", {})
                metrics = evaluation.get("metrics") or evaluation.get("data", {}).get("report", {}).get("metrics")
                if metrics:
                    break
        failures = [result.error.message] if result.error else []
        output = {"status": result.status, "metrics": metrics or {}, "failures": failures,
                  "report": str(workspace / "report.json")}
        self.cache[key] = output
        self.workspace.mkdir(parents=True, exist_ok=True)
        with self.cache_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"key": key, "result": output}, sort_keys=True, ensure_ascii=True))
            stream.write("\n")
        return {**output, "cache_hit": False, "actual_cost_s": round(time.monotonic() - started, 6)}


class MeshMeshEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(self, tasks: tuple[BenchmarkTask, ...], workspace: Path, *, seed: int = 1,
                 evaluator=None, use_history: bool = True, cost_penalty: float = 0.05,
                 allow_algorithm: bool = True):
        super().__init__()
        if not tasks:
            raise ValueError("MeshMeshEnv requires at least one task")
        self.tasks = tuple(tasks)
        self.workspace = workspace.resolve()
        self.evaluator = evaluator or CachedSkillEvaluator(self.workspace)
        self.use_history = use_history
        self.cost_penalty = cost_penalty
        self.allow_algorithm = allow_algorithm
        self.action_space = gym.spaces.Discrete(6)
        self.observation_space = gym.spaces.Box(-10.0, 10.0, shape=(STATE_DIM,), dtype=np.float32)
        self.reset(seed=seed)

    def _select_task(self, task_id: str | None):
        if task_id is None:
            return self.tasks[int(self.np_random.integers(len(self.tasks)))]
        for task in self.tasks:
            if task.task_id == task_id:
                return task
        raise KeyError(task_id)

    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        options = options or {}
        self.task = self._select_task(options.get("task_id"))
        self.global_index = 1
        local_grid = LOCAL_GRIDS[self.task.case]
        default_local = self.task.to_task().constraints.local_size_mm
        self.local_index = min(range(len(local_grid)), key=lambda index: abs(local_grid[index] - default_local))
        self.algorithm_index = 0
        self.remaining = 3
        self.metrics = {}
        self.last_action = -1
        self.previous_reward = 0.0
        self.repeat_count = 0
        self.invalid_actions = 0
        self.previous_j = 0.0
        self.done = False
        self.passed = False
        self.best_candidate = None
        self.generation_count = 0
        self.actual_cost_s = 0.0
        self.cache_hits = 0
        return self._observation(), {"task_id": self.task.task_id}

    def _constraints(self):
        default = self.task.to_task().constraints
        return replace(default, global_size_mm=GLOBAL_GRID[self.global_index],
                       local_size_mm=LOCAL_GRIDS[self.task.case][self.local_index],
                       algorithm=ALGORITHMS[self.algorithm_index]).to_dict()

    def _observation(self):
        geometry = GeometrySpec.from_case(self.task.case)
        features = geometry.features
        geometry_vector = [
            features["hole_count"] / 2.0,
            float(features["has_concave_corner"]),
            float(features["has_narrow_gap"]),
            (features["narrow_gap_width_mm"] or 0.0),
            features["boundary_count"] / 10.0,
            (features["minimum_feature_scale_mm"] or 0.0) / 5.0,
        ]
        task_vector = [self.task.max_triangles / 1000.0, self.task.min_shape_quality]
        parameter_vector = [self.global_index / 3.0, self.local_index / 3.0,
                            float(self.algorithm_index == 0), float(self.algorithm_index == 1)]
        metric_vector = [
            float(self.metrics.get("min_shape_quality", 0.0)),
            float(self.metrics.get("shape_quality_p05", 0.0)),
            float(self.metrics.get("low_shape_quality_fraction", 0.0)),
            float(self.metrics.get("triangles", 0)) / self.task.max_triangles,
            min(float(self.metrics.get("analytic_area_error_mm2", 0.0)) / 10.0, 1.0),
        ]
        history_vector = [0.0] * 6
        if self.use_history and self.last_action >= 0:
            history_vector[self.last_action] = 1.0
        history_vector.extend([self.previous_reward / 2.0 if self.use_history else 0.0,
                               self.repeat_count / 3.0 if self.use_history else 0.0])
        vector = geometry_vector + task_vector + parameter_vector + metric_vector + history_vector + [self.remaining / 3.0]
        return np.asarray(vector, dtype=np.float32)

    def _legal(self, failures: list[str], metrics: dict):
        if metrics.get("degenerate_triangles", 0) or metrics.get("inverted_triangles", 0):
            return False
        tokens = ("Boundary", "Mesh area", "Euler", "domain", "excluded", "Gap", "corner", "analytic", "polygon")
        return not any(any(token in failure for token in tokens) for failure in failures)

    def _j(self, metrics: dict):
        return (0.45 * float(metrics.get("min_shape_quality", 0.0))
                + 0.25 * float(metrics.get("shape_quality_p05", 0.0))
                - 0.15 * float(metrics.get("low_shape_quality_fraction", 1.0))
                - 0.10 * min(float(metrics.get("triangles", 0)) / self.task.max_triangles, 2.0)
                - 0.05 * min(float(metrics.get("analytic_area_error_mm2", 0.0)) / 10.0, 1.0))

    def _finish(self, reward, terminated, info):
        self.done = True
        return self._observation(), float(reward), bool(terminated), False, info

    def step(self, action):
        if self.done:
            raise gym.error.ResetRequired("Call reset before step after termination")
        action = int(action)
        info = {"task_id": self.task.task_id, "action": action, "constraints": self._constraints()}
        if action == 5:
            reward = -0.2
            info["termination_reason"] = "agent_stop"
            return self._finish(reward, True, info)

        new_global, new_local, new_algorithm = self.global_index, self.local_index, self.algorithm_index
        if action == 0:
            new_global += 1
        elif action == 1:
            new_global -= 1
        elif action == 2:
            new_local += 1
        elif action == 3:
            new_local -= 1
        elif action == 4 and self.allow_algorithm:
            new_algorithm = 1 - self.algorithm_index
        else:
            new_global = self.global_index
        valid = (0 <= new_global < len(GLOBAL_GRID)
                 and 0 <= new_local < len(LOCAL_GRIDS[self.task.case])
                 and action != 4)
        if action == 4:
            valid = self.allow_algorithm
        if not valid:
            self.invalid_actions += 1
            previous_action = self.last_action
            self.last_action = action
            self.repeat_count = self.repeat_count + 1 if action == previous_action else 1
            reward = -0.05
            info["termination_reason"] = "invalid_action"
            if self.invalid_actions >= 3:
                reward -= 0.5
                return self._finish(reward, True, info)
            return self._observation(), reward, False, False, info

        self.global_index, self.local_index, self.algorithm_index = new_global, new_local, new_algorithm
        self.remaining -= 1
        self.generation_count += 1
        candidate = self.evaluator.evaluate(self.task, self._constraints())
        self.actual_cost_s += candidate.get("actual_cost_s", 0.0)
        self.cache_hits += int(candidate.get("cache_hit", False))
        self.metrics = candidate["metrics"]
        failures = candidate.get("failures", [])
        info.update(candidate)
        legal = self._legal(failures, self.metrics)
        if not legal:
            self.last_action = action
            self.previous_reward = -1.0 - self.cost_penalty
            info["termination_reason"] = "invalid_mesh"
            return self._finish(self.previous_reward, True, info)

        current_j = self._j(self.metrics)
        reward = current_j - self.previous_j - self.cost_penalty
        self.previous_j = current_j
        if candidate["status"] == "passed":
            reward += 1.0
            self.passed = True
            self.best_candidate = candidate
            self.last_action = action
            self.previous_reward = reward
            info["termination_reason"] = "passed"
            return self._finish(reward, True, info)

        reward -= 0.2
        if self.best_candidate is None or current_j > self.best_candidate.get("_j", -1e9):
            self.best_candidate = {**candidate, "_j": current_j}
        previous_action = self.last_action
        self.last_action = action
        self.repeat_count = self.repeat_count + 1 if action == previous_action else 1
        self.previous_reward = reward
        if self.remaining <= 0:
            reward -= 0.5
            info["termination_reason"] = "budget_exhausted"
            return self._finish(reward, True, info)
        if self.repeat_count >= 3:
            reward -= 0.5
            info["termination_reason"] = "repeated_action"
            return self._finish(reward, True, info)
        info["termination_reason"] = "continue"
        return self._observation(), float(reward), False, False, info
