"""Run a small, deterministic mesh-decision experiment without Gmsh."""

from pathlib import Path

from ..runtime.files import atomic_write_json
from .dqn import DQNConfig, QNetwork, evaluate_policy, train_dqn
from .env import MeshMeshEnv
from .toy import TOY_TASKS, ToyMeshEvaluator


def run_toy_experiment(
    output_dir: Path,
    *,
    seed: int = 1,
    episodes: int = 200,
    eval_episodes: int = 20,
) -> dict:
    if episodes <= 0:
        raise ValueError("episodes must be positive")
    if eval_episodes <= 0:
        raise ValueError("eval_episodes must be positive")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    evaluator = ToyMeshEvaluator()
    train_tasks = tuple(task for task in TOY_TASKS if task.split == "train")
    validation_tasks = tuple(task for task in TOY_TASKS if task.split == "validation")
    test_tasks = tuple(task for task in TOY_TASKS if task.split == "test")

    config = DQNConfig(
        episodes=episodes,
        hidden_size=32,
        buffer_size=2000,
        batch_size=16,
        target_update=25,
    )
    train_env = MeshMeshEnv(train_tasks, output_dir, seed=seed, evaluator=evaluator)
    training = train_dqn(train_env, config, seed, output_dir / "training")
    network = QNetwork.load(
        output_dir / "training" / "q_network.npz",
        train_env.observation_space.shape[0],
        train_env.action_space.n,
        hidden_size=config.hidden_size,
    )

    validation_env = MeshMeshEnv(validation_tasks, output_dir, seed=seed, evaluator=evaluator)
    validation = evaluate_policy(validation_env, network, eval_episodes)
    test_env = MeshMeshEnv(test_tasks, output_dir, seed=seed, evaluator=evaluator)
    test = evaluate_policy(test_env, network, eval_episodes)
    atomic_write_json(output_dir / "validation.json", validation)
    atomic_write_json(output_dir / "test.json", test)
    atomic_write_json(output_dir / "tasks.json", [task.to_dict() for task in TOY_TASKS])

    summary = {
        "scope": "toy deterministic mesh decision",
        "status": "completed",
        "seed": seed,
        "config": {"episodes": episodes, "eval_episodes": eval_episodes, "dqn": config.to_dict()},
        "training": training,
        "validation": validation,
        "test": test,
        "evaluator": {
            "model": "toy-mesh-v1",
            "cache_size": len(evaluator.cache),
            "evaluations": evaluator.evaluations,
            "cache_hits": evaluator.cache_hits,
        },
        "limitations": [
            "Toy metrics are synthetic and must not be reported as real mesh quality.",
            "The next step is to replace ToyMeshEvaluator with CachedSkillEvaluator.",
        ],
    }
    atomic_write_json(output_dir / "summary.json", summary)
    return summary
