"""
run_experiments.py — Trains candidate models and logs each one to MLflow.
"""

import logging
import random

from src.mlops.mlflow_handler import MlflowHandler
from src.model.classifier_model import evaluate_classifier, fit_classifier
from src.model.dataset import build_dataset

logger = logging.getLogger()

C_LOG10_RANGE = (-4.0, 2.0)
CLASS_WEIGHT_CHOICES = (None, "balanced")


class ExperimentRunner:
    """Trains candidates with random hyperparameters and logs them to MLflow."""

    def __init__(self, *, mlflow_handler: MlflowHandler) -> None:
        """
        Create the runner.

        Args:
            mlflow_handler: Handler that logs the runs to MLflow.
        """
        self._mlflow_handler = mlflow_handler

    def run(self, *, n_runs: int, seed: int = 42) -> list[str]:
        """
        Train and log `n_runs` candidate models.

        Every run uses the same data split, so the metrics are comparable.

        Args:
            n_runs: Number of candidate models to train.
            seed: Seed for the dataset and for the hyperparameter sampling.

        Returns:
            The MLflow run IDs, in training order.
        """
        dataset = build_dataset(seed=seed)
        rng = random.Random(seed)

        run_ids = []
        for index in range(n_runs):
            params = self._sample_hyperparameters(rng=rng)
            model = fit_classifier(X=dataset.X_train, y=dataset.y_train, **params)
            metrics = evaluate_classifier(
                model=model, X=dataset.X_test, y=dataset.y_test
            )
            logged_run = self._mlflow_handler.log_run(
                run_name=f"candidate-{index}",
                params=params,
                metrics=metrics,
                model=model,
                sample_input=dataset.X_train,
            )
            run_ids.append(logged_run.run_id)
        return run_ids

    def _sample_hyperparameters(self, *, rng: random.Random) -> dict:
        """
        Sample random hyperparameters for one candidate model.

        Args:
            rng: Random generator, so the sampling is reproducible.

        Returns:
            Dictionary with the regularization strength C (log-uniform) and the
            class_weight.
        """
        low, high = C_LOG10_RANGE
        return {
            "C": round(10 ** rng.uniform(low, high), 6),
            "class_weight": rng.choice(CLASS_WEIGHT_CHOICES),
        }
