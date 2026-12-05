"""Small deterministic Gaussian-process optimizer for two mesh-size parameters."""

import math

import numpy as np


def _kernel(first: np.ndarray, second: np.ndarray, length_scale: float = 0.7) -> np.ndarray:
    first = np.atleast_2d(first)
    second = np.atleast_2d(second)
    squared = ((first[:, None, :] - second[None, :, :]) ** 2).sum(axis=2)
    return np.exp(-0.5 * squared / length_scale ** 2)


def expected_improvement(observed_x: np.ndarray, observed_y: np.ndarray,
                         candidates: np.ndarray, noise: float = 1e-6) -> np.ndarray:
    mean = float(observed_y.mean())
    std = float(observed_y.std())
    normalized = (observed_y - mean) / std if std > 1e-12 else np.zeros_like(observed_y)
    kernel = _kernel(observed_x, observed_x) + noise * np.eye(len(observed_x))
    cross = _kernel(candidates, observed_x)
    mean_prediction = cross @ np.linalg.solve(kernel, normalized)
    solved = np.linalg.solve(kernel, cross.T).T
    variance = np.maximum(1e-12, 1.0 - np.sum(cross * solved, axis=1))
    std_prediction = np.sqrt(variance)
    improvement = mean_prediction - normalized.max() - 0.01
    z = np.divide(improvement, std_prediction, out=np.zeros_like(improvement), where=std_prediction > 0)
    cdf = np.array([0.5 * (1.0 + math.erf(value / math.sqrt(2.0))) for value in z])
    pdf = np.exp(-0.5 * z ** 2) / math.sqrt(2.0 * math.pi)
    return improvement * cdf + std_prediction * pdf


def acquisition_candidate(observed_x: np.ndarray, observed_y: np.ndarray,
                          lower: np.ndarray, upper: np.ndarray, grid_size: int = 20) -> np.ndarray:
    axes = [np.linspace(lower[index], upper[index], grid_size) for index in range(len(lower))]
    mesh = np.meshgrid(*axes, indexing="ij")
    candidates = np.stack([axis.ravel() for axis in mesh], axis=1)
    if len(lower) == 2:
        candidates = candidates[candidates[:, 1] < candidates[:, 0]]
    if not len(candidates):
        raise ValueError("No feasible acquisition candidates")
    acquisition = expected_improvement(observed_x, observed_y, candidates)
    return candidates[int(np.argmax(acquisition))]
