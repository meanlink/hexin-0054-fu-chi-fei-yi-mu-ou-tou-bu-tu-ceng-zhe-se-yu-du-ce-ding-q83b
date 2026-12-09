from math import sqrt

import numpy as np


def soft(matrix, cutoff):
    return np.sign(matrix) * np.maximum(np.abs(matrix) - cutoff, 0)


def separate(matrix, *, rounds=700, tolerance=1e-7):
    size = np.linalg.norm(matrix, "fro")
    if size == 0:
        return np.zeros_like(matrix), np.zeros_like(matrix), 0.0, 0

    penalty = 1 / sqrt(max(matrix.shape))
    spectral = np.linalg.norm(matrix, 2)
    multiplier = matrix / max(spectral, np.abs(matrix).max() / penalty)
    regularization = 1.25 / spectral
    maximum = regularization * 1e6
    sparse = np.zeros_like(matrix)
    rank = 0

    for _ in range(rounds):
        u, singular, v = np.linalg.svd(matrix - sparse + multiplier / regularization, full_matrices=False)
        singular = np.maximum(singular - 1 / regularization, 0)
        low = (u * singular) @ v
        rank = int(np.count_nonzero(singular > 1e-7))
        sparse = soft(matrix - low + multiplier / regularization, penalty / regularization)
        residual = matrix - low - sparse
        relative = float(np.linalg.norm(residual, "fro") / size)
        if relative <= tolerance:
            return low, sparse, relative, rank
        multiplier += regularization * residual
        regularization = min(regularization * 1.5, maximum)
    return low, sparse, relative, rank
