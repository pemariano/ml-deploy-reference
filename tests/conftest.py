"""
tests/conftest.py — Fixtures shared by the unit tests.
"""

import numpy as np
import pytest
from sklearn.linear_model import LogisticRegression


@pytest.fixture
def trained_model():
    """A tiny fitted model with 4 features, so tests never wait for real training."""
    rng = np.random.default_rng(0)
    X = rng.standard_normal((60, 4))
    y = (X[:, 0] + X[:, 1] > 0).astype(int)
    return LogisticRegression().fit(X, y)
