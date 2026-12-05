"""Small NumPy DQN for the discrete mesh-decision environment."""

from collections import deque
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import time

import numpy as np

from ..runtime.files import atomic_write_json
from .env import MeshMeshEnv


@dataclass(frozen=True)
class DQNConfig:
    episodes: int = 300
    learning_rate: float = 1e-3
    gamma: float = 0.95
    epsilon_start: float = 1.0
    epsilon_end: float = 0.05
    buffer_size: int = 5000
    batch_size: int = 32
    target_update: int = 50
    hidden_size: int = 64

    def to_dict(self):
        return asdict(self)


class QNetwork:
    def __init__(self, input_dim: int, output_dim: int, hidden_size: int = 64, seed: int = 1):
        rng = np.random.default_rng(seed)
        self.params = [
            rng.normal(0, np.sqrt(2 / input_dim), (input_dim, hidden_size)), np.zeros(hidden_size),
            rng.normal(0, np.sqrt(2 / hidden_size), (hidden_size, hidden_size)), np.zeros(hidden_size),
            rng.normal(0, np.sqrt(1 / hidden_size), (hidden_size, output_dim)), np.zeros(output_dim),
        ]
        self.adam_m = [np.zeros_like(parameter) for parameter in self.params]
        self.adam_v = [np.zeros_like(parameter) for parameter in self.params]
        self.adam_step = 0

    def forward(self, states):
        x = np.atleast_2d(states).astype(float)
        w1, b1, w2, b2, w3, b3 = self.params
        z1 = x @ w1 + b1
        a1 = np.maximum(z1, 0)
        z2 = a1 @ w2 + b2
        a2 = np.maximum(z2, 0)
        q = a2 @ w3 + b3
        return q, (x, a1, a2)

    def predict(self, states):
        return self.forward(states)[0]

    def copy_from(self, other):
        self.params = [parameter.copy() for parameter in other.params]

    def train_batch(self, states, actions, targets, learning_rate: float):
        q, (x, a1, a2) = self.forward(states)
        gradient = np.zeros_like(q)
        gradient[np.arange(len(actions)), actions] = 2 * (q[np.arange(len(actions)), actions] - targets) / len(actions)
        w1, b1, w2, b2, w3, b3 = self.params
        dw3 = a2.T @ gradient
        db3 = gradient.sum(axis=0)
        da2 = gradient @ w3.T
        dz2 = da2 * (a2 > 0)
        dw2 = a1.T @ dz2
        db2 = dz2.sum(axis=0)
        da1 = dz2 @ w2.T
        dz1 = da1 * (a1 > 0)
        dw1 = x.T @ dz1
        db1 = dz1.sum(axis=0)
        gradients = [dw1, db1, dw2, db2, dw3, db3]
        self.adam_step += 1
        beta1, beta2, epsilon = 0.9, 0.999, 1e-8
        for index, (parameter, grad) in enumerate(zip(self.params, gradients)):
            self.adam_m[index] = beta1 * self.adam_m[index] + (1 - beta1) * grad
            self.adam_v[index] = beta2 * self.adam_v[index] + (1 - beta2) * grad ** 2
            m_hat = self.adam_m[index] / (1 - beta1 ** self.adam_step)
            v_hat = self.adam_v[index] / (1 - beta2 ** self.adam_step)
            self.params[index] = parameter - learning_rate * m_hat / (np.sqrt(v_hat) + epsilon)

    def save(self, path: Path):
        np.savez(path, **{f"param_{index}": parameter for index, parameter in enumerate(self.params)})

    @classmethod
    def load(cls, path: Path, input_dim: int, output_dim: int, hidden_size: int = 64):
        network = cls(input_dim, output_dim, hidden_size)
        data = np.load(path)
        network.params = [data[f"param_{index}"] for index in range(len(network.params))]
        return network


class ReplayBuffer:
    def __init__(self, capacity: int):
        self.records = deque(maxlen=capacity)

    def add(self, state, action, reward, next_state, terminated):
        self.records.append((np.asarray(state, dtype=np.float32), int(action), float(reward),
                             np.asarray(next_state, dtype=np.float32), bool(terminated)))

    def sample(self, batch_size: int, rng: np.random.Generator):
        indices = rng.choice(len(self.records), size=batch_size, replace=False)
        states, actions, rewards, next_states, terminated = zip(*(self.records[index] for index in indices))
        return np.asarray(states), np.asarray(actions), np.asarray(rewards), np.asarray(next_states), np.asarray(terminated)

    def __len__(self):
        return len(self.records)


def _allowed_actions(env: MeshMeshEnv):
    return [0, 1, 2, 3, 5] if not env.allow_algorithm else list(range(6))


def train_dqn(env: MeshMeshEnv, config: DQNConfig, seed: int, output_dir: Path) -> dict:
    output_dir.mkdir(parents=True)
    rng = np.random.default_rng(seed)
    online = QNetwork(env.observation_space.shape[0], env.action_space.n, config.hidden_size, seed)
    target = QNetwork(env.observation_space.shape[0], env.action_space.n, config.hidden_size, seed)
    target.copy_from(online)
    buffer = ReplayBuffer(config.buffer_size)
    learning_curve = output_dir / "learning_curve.jsonl"
    started = time.monotonic()
    update_count = 0
    with learning_curve.open("w", encoding="utf-8") as stream:
        for episode in range(config.episodes):
            state, _ = env.reset(seed=seed + episode)
            done = False
            total_reward = 0.0
            steps = 0
            epsilon = config.epsilon_start + (config.epsilon_end - config.epsilon_start) * episode / max(1, config.episodes - 1)
            while not done:
                if rng.random() < epsilon:
                    action = int(rng.choice(_allowed_actions(env)))
                else:
                    action = int(np.argmax(online.predict(state)))
                next_state, reward, terminated, truncated, info = env.step(action)
                buffer.add(state, action, reward, next_state, terminated or truncated)
                if len(buffer) >= config.batch_size:
                    states, actions, rewards, next_states, dones = buffer.sample(config.batch_size, rng)
                    next_q = target.predict(next_states).max(axis=1)
                    targets = rewards + config.gamma * next_q * (~dones)
                    online.train_batch(states, actions, targets, config.learning_rate)
                    update_count += 1
                    if update_count % config.target_update == 0:
                        target.copy_from(online)
                total_reward += reward
                steps += 1
                state = next_state
                done = terminated or truncated
            record = {"episode": episode + 1, "return": total_reward, "success": env.passed,
                      "steps": steps, "epsilon": epsilon, "cache_hits": env.cache_hits,
                      "actual_cost_s": env.actual_cost_s, "cache_size": len(env.evaluator.cache)}
            stream.write(json.dumps(record, sort_keys=True) + "\n")
    online.save(output_dir / "q_network.npz")
    summary = {"seed": seed, "config": config.to_dict(), "episodes": config.episodes,
               "updates": update_count, "elapsed_s": round(time.monotonic() - started, 6),
               "cache_size": len(env.evaluator.cache), "actual_candidate_cost_s": env.actual_cost_s,
               "learning_curve": learning_curve.name, "checkpoint": "q_network.npz"}
    atomic_write_json(output_dir / "training_summary.json", summary)
    return summary


def evaluate_policy(env: MeshMeshEnv, network: QNetwork, episodes_per_task: int = 10) -> dict:
    records = []
    for task in env.tasks:
        for episode in range(episodes_per_task):
            state, _ = env.reset(options={"task_id": task.task_id})
            done = False
            total_reward = 0.0
            while not done:
                action = int(np.argmax(network.predict(state)))
                state, reward, terminated, truncated, info = env.step(action)
                total_reward += reward
                done = terminated or truncated
            candidate = env.best_candidate or {}
            records.append({"task_id": task.task_id, "success": env.passed, "return": total_reward,
                            "steps": env.generation_count, "metrics": candidate.get("metrics", env.metrics),
                            "cache_hits": env.cache_hits, "actual_cost_s": env.actual_cost_s,
                            "termination_reason": info.get("termination_reason")})
    output = {}
    for task in env.tasks:
        subset = [record for record in records if record["task_id"] == task.task_id]
        output[task.task_id] = {
            "episodes": len(subset),
            "success_rate": sum(record["success"] for record in subset) / len(subset),
            "mean_return": float(np.mean([record["return"] for record in subset])),
            "mean_steps": float(np.mean([record["steps"] for record in subset])),
            "mean_actual_cost_s": float(np.mean([record["actual_cost_s"] for record in subset])),
            "mean_min_shape_quality": float(np.mean([record["metrics"].get("min_shape_quality", 0) for record in subset])),
            "mean_low_quality_fraction": float(np.mean([record["metrics"].get("low_shape_quality_fraction", 1) for record in subset])),
            "mean_triangles": float(np.mean([record["metrics"].get("triangles", 0) for record in subset])),
            "termination_reasons": {reason: sum(record["termination_reason"] == reason for record in subset)
                                    for reason in sorted({record["termination_reason"] for record in subset})},
        }
    return {"tasks": output, "records": records}
