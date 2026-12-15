"""
classifier_model.py — Everything that fits, evaluates and uses the scikit-learn model.

These functions know nothing about MLflow, S3 or disk: they receive the data or the
model and return a result.
"""

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score

from src.storage.champion_handler import ChampionModel

MAX_ITER = 200


def fit_classifier(*, X: np.ndarray, y: np.ndarray, **params) -> LogisticRegression:
    """
    Fit a logistic regression.

    Args:
        X: Training features.
        y: Training labels.
        **params: Hyperparameters passed to LogisticRegression (for example C).

    Returns:
        The fitted model.
    """
    model = LogisticRegression(max_iter=MAX_ITER, **params)
    return model.fit(X, y)


def evaluate_classifier(
    *, model: LogisticRegression, X: np.ndarray, y: np.ndarray
) -> dict[str, float]:
    """
    Compute the metrics of a model on a dataset.

    Args:
        model: The fitted model.
        X: Features to evaluate on.
        y: True labels.

    Returns:
        Dictionary with "roc_auc" and "accuracy".
    """
    probabilities = model.predict_proba(X)[:, 1]
    return {
        "roc_auc": float(roc_auc_score(y, probabilities)),
        "accuracy": float(accuracy_score(y, probabilities > 0.5)),
    }


def predict(*, champion: ChampionModel, features: list[float]) -> dict:
    """
    Make a prediction from a list of features.

    Args:
        champion: The champion model to predict with.
        features: List of feature values for a single sample.

    Returns:
        Dictionary containing:
            - prediction: The predicted class label.
            - probability: The confidence probability (0-1) rounded to 4 decimal places.
            - model_version: The version of the champion that made the prediction.
    """
    X = np.array(features).reshape(1, -1)
    prediction = int(champion.estimator.predict(X)[0])
    probability = float(champion.estimator.predict_proba(X).max())
    return {
        "prediction": prediction,
        "probability": round(probability, 4),
        "model_version": champion.version,
    }
