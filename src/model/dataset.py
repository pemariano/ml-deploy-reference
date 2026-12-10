"""
dataset.py — Synthetic dataset for the placeholder model.

The data is a stand-in: the point of the project is everything around the model.
"""

from dataclasses import dataclass

import numpy as np
from sklearn.model_selection import train_test_split

N_SAMPLES = 300
N_FEATURES = 4
LABEL_NOISE = 0.8
TEST_SIZE = 0.3


@dataclass(frozen=True)
class Dataset:
    """
    Train and test split of the synthetic data.

    Attributes:
        X_train: Training features.
        X_test: Test features.
        y_train: Training labels.
        y_test: Test labels.
    """

    X_train: np.ndarray
    X_test: np.ndarray
    y_train: np.ndarray
    y_test: np.ndarray


def build_dataset(*, seed: int) -> Dataset:
    """
    Generate the synthetic data and split it into train and test sets.

    The label follows a simple rule (class 1 when X[0] + X[1] > 0) with Gaussian
    noise added, so models with different hyperparameters get different metrics.

    Args:
        seed: Seed that makes the data and the split reproducible.

    Returns:
        The train and test split.
    """
    rng = np.random.default_rng(seed)
    X = rng.standard_normal((N_SAMPLES, N_FEATURES))
    noise = LABEL_NOISE * rng.standard_normal(N_SAMPLES)
    y = (X[:, 0] + X[:, 1] + noise > 0).astype(int)

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=TEST_SIZE, random_state=seed, stratify=y
    )
    return Dataset(X_train=X_train, X_test=X_test, y_train=y_train, y_test=y_test)
