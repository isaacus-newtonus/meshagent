"""Multi-seed DQN experiment, ablation, and Phase 4 baseline comparison."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path

import numpy as np

from ..benchmarks.catalog import BenchmarkCatalog
from ..runtime.files import atomic_write_json
from .dqn import DQNConfig, QNetwork, evaluate_policy, train_dqn
from .env import CachedSkillEvaluator, MeshMeshEnv


@dataclass(frozen=True)
class ExperimentConfig:
    seeds: tuple[int, ...] = (1, 7, 42)
    episodes: int = 300
    eval_episodes: int = 10
    ablation_episodes: int = 150
    run_ablations: bool = True

    def to_dict(self):
        return {"seeds": list(self.seeds), "episodes": self.episodes,
                "eval_episodes": self.eval_episodes, "ablation_episodes": self.ablation_episodes,
                "run_ablations": self.run_ablations}


def _test_summary(evaluations):
    records = [record for evaluation in evaluations for record in evaluation["records"]]
    return {
        "runs": len(records),
        "success_rate": float(np.mean([record["success"] for record in records])),
        "success_std": float(np.std([record["success"] for record in records])),
        "mean_min_shape_quality": float(np.mean([record["metrics"].get("min_shape_quality", 0) for record in records])),
        "mean_low_quality_fraction": float(np.mean([record["metrics"].get("low_shape_quality_fraction", 1) for record in records])),
        "mean_triangles": float(np.mean([record["metrics"].get("triangles", 0) for record in records])),
        "mean_steps": float(np.mean([record["steps"] for record in records])),
        "mean_actual_cost_s": float(np.mean([record["actual_cost_s"] for record in records])),
    }


def run_experiment(catalog: BenchmarkCatalog, workspace: Path, baseline_summary_path: Path,
                   config: ExperimentConfig | None = None) -> dict:
    config = config or ExperimentConfig()
    workspace.mkdir(parents=True)
    evaluator = CachedSkillEvaluator(workspace / "cache")
    train_tasks = catalog.by_split("train")
    validation_tasks = catalog.by_split("validation")
    test_tasks = catalog.by_split("test")
    seed_results = []
    test_evaluations = []

    for seed in config.seeds:
        seed_dir = workspace / "seeds" / str(seed)
        train_env = MeshMeshEnv(train_tasks, workspace, seed=seed, evaluator=evaluator)
        training = train_dqn(train_env, DQNConfig(episodes=config.episodes), seed, seed_dir / "training")
        network = QNetwork.load(seed_dir / "training/q_network.npz", train_env.observation_space.shape[0],
                                train_env.action_space.n)
        validation_env = MeshMeshEnv(validation_tasks, workspace, seed=seed, evaluator=evaluator)
        validation = evaluate_policy(validation_env, network, config.eval_episodes)
        test_env = MeshMeshEnv(test_tasks, workspace, seed=seed, evaluator=evaluator)
        test = evaluate_policy(test_env, network, config.eval_episodes)
        atomic_write_json(seed_dir / "validation.json", validation)
        atomic_write_json(seed_dir / "test.json", test)
        seed_results.append({"seed": seed, "training": training, "validation": validation, "test": test})
        test_evaluations.append(test)

    ablations = {}
    if config.run_ablations:
        for name, options in (
            ("no_history", {"use_history": False}),
            ("no_cost", {"cost_penalty": 0.0}),
            ("no_algorithm", {"allow_algorithm": False}),
        ):
            ablation_dir = workspace / "ablations" / name
            env = MeshMeshEnv(train_tasks, workspace, seed=1, evaluator=evaluator, **options)
            train_dqn(env, DQNConfig(episodes=config.ablation_episodes), 1, ablation_dir / "training")
            network = QNetwork.load(ablation_dir / "training/q_network.npz", env.observation_space.shape[0],
                                    env.action_space.n)
            test_env = MeshMeshEnv(test_tasks, workspace, seed=1, evaluator=evaluator, **options)
            evaluation = evaluate_policy(test_env, network, config.eval_episodes)
            atomic_write_json(ablation_dir / "test.json", evaluation)
            ablations[name] = evaluation

    baseline_summary = json.loads(baseline_summary_path.read_text(encoding="utf-8"))
    baseline_test = {}
    for baseline, data in baseline_summary.get("metrics", {}).items():
        test = data.get("by_split", {}).get("test")
        if test:
            baseline_test[baseline] = test

    selected_seed = max(seed_results, key=lambda item: (
        np.mean([task["success_rate"] for task in item["validation"]["tasks"].values()]),
        np.mean([task["mean_min_shape_quality"] for task in item["validation"]["tasks"].values()]),
    ))["seed"]
    summary = {
        "scope": "Phase 5 discrete DQN mesh decision",
        "status": "completed",
        "config": config.to_dict(),
        "catalog_sha256": catalog.config_hash(),
        "selected_seed_by_validation": selected_seed,
        "seeds": seed_results,
        "rl_test": _test_summary(test_evaluations),
        "phase4_baseline_test": baseline_test,
        "ablations": {name: _test_summary([evaluation]) for name, evaluation in ablations.items()},
        "training_cost": {"cache_size": len(evaluator.cache),
                          "candidate_evaluations": len(evaluator.cache),
                          "note": "cache misses are shared across seeds and ablations"},
        "real_llm_only": "NOT RUN",
    }
    atomic_write_json(workspace / "summary.json", summary)
    return summary
