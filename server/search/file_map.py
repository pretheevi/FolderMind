"""Places files on a flat map, so that files with a similar meaning are near each other.

A file's position in meaning is the average of its chunks' embeddings. t-SNE brings
those 768 numbers down to two, keeping neighbours together. Distances between groups
far apart say little, so each file also gets its closest files by the full numbers."""
import numpy as np

NEAREST = 5
PERPLEXITY = 20  # about how many neighbours each file tries to stay with
ROUNDS = 300


def _unit(rows: np.ndarray) -> np.ndarray:
    return rows / np.maximum(np.linalg.norm(rows, axis=1, keepdims=True), 1e-12)


def _squared_distances(points: np.ndarray) -> np.ndarray:
    lengths = (points ** 2).sum(axis=1)
    return np.maximum(lengths[:, None] + lengths[None, :] - 2 * points @ points.T, 0)


def _neighbour_weights(distances: np.ndarray, perplexity: float) -> np.ndarray:
    """How much each file counts as a neighbour of each other one. The width of
    every file's neighbourhood is found by halving, so dense and sparse places both work."""
    count = len(distances)
    low, high = np.zeros(count), np.full(count, np.inf)
    sharpness = np.ones(count)
    others = distances + np.diag(np.full(count, np.inf))
    others -= others.min(axis=1, keepdims=True)  # so the nearest never rounds to nothing
    others[~np.isfinite(others)] = 0
    for _ in range(50):
        weights = np.exp(-others * sharpness[:, None])
        np.fill_diagonal(weights, 0)
        weights /= weights.sum(axis=1, keepdims=True)
        entropy = -(weights * np.log(np.maximum(weights, 1e-12))).sum(axis=1)
        wide = entropy > np.log(perplexity)
        low = np.where(wide, sharpness, low)
        high = np.where(wide, high, sharpness)
        sharpness = np.where(np.isinf(high), sharpness * 2, (low + high) / 2)
    weights = (weights + weights.T) / (2 * count)
    return np.maximum(weights, 1e-12)


def layout(vectors: np.ndarray) -> np.ndarray:
    """x and y between 0 and 1 for every row. The same rows give the same map."""
    count = len(vectors)
    if count < 4:
        return np.array([[0.5, 0.5], [0.3, 0.5], [0.7, 0.5]][:count] if count != 2 else [[0.3, 0.5], [0.7, 0.5]])
    unit = _unit(vectors.astype(np.float32))
    centred = unit - unit.mean(axis=0)
    u, s, _ = np.linalg.svd(centred, full_matrices=False)
    start = (u[:, :2] * s[:2]).astype(np.float32)
    points = start / max(float(start[:, 0].std()), 1e-12) * 1e-2
    wanted = _neighbour_weights(_squared_distances(unit), min(PERPLEXITY, (count - 1) / 3)).astype(np.float32)
    speed, gains, step = max(count / 12, 50), np.ones_like(points), np.zeros_like(points)
    for round_ in range(ROUNDS):
        near = 1 / (1 + _squared_distances(points))
        np.fill_diagonal(near, 0)
        now = np.maximum(near / near.sum(), 1e-12)
        pull = (wanted * (4 if round_ < 100 else 1) - now) * near
        slope = 4 * (pull.sum(axis=1)[:, None] * points - pull @ points)
        gains = np.where((slope > 0) != (step > 0), gains + 0.2, gains * 0.8).clip(0.01)
        step = (0.5 if round_ < 100 else 0.8) * step - speed * gains * slope
        points += step
        points -= points.mean(axis=0)
    spread = points.max(axis=0) - points.min(axis=0)
    return (points - points.min(axis=0)) / np.maximum(spread, 1e-12)


def nearest(vectors: np.ndarray) -> list[list[tuple[int, float]]]:
    """For every row, the rows most like it, with their cosine similarity."""
    unit = _unit(vectors)
    alike = unit @ unit.T
    np.fill_diagonal(alike, -np.inf)
    keep = min(NEAREST, len(vectors) - 1)
    return [[(int(j), float(row[j])) for j in np.argsort(row)[::-1][:keep]] for row in alike]
