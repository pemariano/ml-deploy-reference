"""
mlflow_handler.py — The only place that talks to MLflow.

Everything else in the project works with plain values (run IDs, versions, models),
so MLflow can be replaced or mocked in one place.
"""

import logging
from dataclasses import dataclass

import mlflow
import numpy as np
from mlflow import MlflowClient
from mlflow.models import infer_signature
from sklearn.linear_model import LogisticRegression

from src.config import MlflowSettings

logger = logging.getLogger()


class NoRunsFoundError(RuntimeError):
    """Raised when there is no run to choose a champion from."""


@dataclass(frozen=True)
class LoggedRun:
    """
    A run that was logged to MLflow.

    Attributes:
        run_id: MLflow run ID.
        version: Registry version of the model that the run registered.
    """

    run_id: str
    version: str


@dataclass(frozen=True)
class RunSummary:
    """
    The best run of the experiment.

    Attributes:
        run_id: MLflow run ID.
        version: Registry version of the model that the run registered.
        metric_name: Metric that was used to rank the runs.
        metric_value: Value of that metric for the run.
    """

    run_id: str
    version: str
    metric_name: str
    metric_value: float


class MlflowHandler:
    """Logs candidate runs to MLflow and manages the champion in the registry."""

    def __init__(
        self,
        *,
        mlflow_settings: MlflowSettings,
        mlflow_client: MlflowClient | None = None,
    ) -> None:
        """
        Create the handler.

        Args:
            mlflow_settings: Settings with the experiment, model and alias names.
            mlflow_client: Client used for the registry and the run search. Defaults
                to a client for the server in the MLFLOW_TRACKING_URI variable.
        """
        self._mlflow_settings = mlflow_settings
        self._mlflow_client = mlflow_client or MlflowClient()

    def log_run(
        self,
        *,
        run_name: str,
        params: dict,
        metrics: dict[str, float],
        model: LogisticRegression,
        sample_input: np.ndarray,
    ) -> LoggedRun:
        """
        Log one candidate: params, metrics and the model, registered in the registry.

        The registry version is also stored as a run tag, so the promotion step can
        find the model of the best run.

        Args:
            run_name: Name shown for the run in the MLflow UI.
            params: Hyperparameters of the model.
            metrics: Metrics of the model.
            model: The fitted model.
            sample_input: Example input, used to record the model signature.

        Returns:
            The run ID and the registry version of the model.
        """
        mlflow.set_experiment(self._mlflow_settings.experiment_name)
        with mlflow.start_run(run_name=run_name) as run:
            mlflow.log_params(params)
            mlflow.log_metrics(metrics)
            model_info = mlflow.sklearn.log_model(
                model,
                name="model",
                signature=infer_signature(
                    sample_input, model.predict_proba(sample_input)
                ),
                input_example=sample_input[:2],
                registered_model_name=self._mlflow_settings.registered_model_name,
            )
            version = str(model_info.registered_model_version)
            mlflow.set_tag(self._mlflow_settings.version_tag, version)
        return LoggedRun(run_id=run.info.run_id, version=version)

    def find_best_run(self) -> RunSummary:
        """
        Find the run with the highest selection metric in the experiment.

        Returns:
            The best run.

        Raises:
            NoRunsFoundError: If the experiment does not exist or has no runs.
        """
        name = self._mlflow_settings.experiment_name
        metric = self._mlflow_settings.selection_metric

        experiment = self._mlflow_client.get_experiment_by_name(name)
        if experiment is None:
            raise NoRunsFoundError(f"Experiment '{name}' does not exist.")

        runs = self._mlflow_client.search_runs(
            experiment_ids=[experiment.experiment_id],
            # A failed run can have metrics but no registered model (log_model failed).
            filter_string=f"metrics.{metric} > 0 and attributes.status = 'FINISHED'",
            order_by=[f"metrics.{metric} DESC"],
            max_results=1,
        )
        if not runs:
            raise NoRunsFoundError(f"Experiment '{name}' has no runs with '{metric}'.")

        best_run = runs[0]
        return RunSummary(
            run_id=best_run.info.run_id,
            version=best_run.data.tags[self._mlflow_settings.version_tag],
            metric_name=metric,
            metric_value=best_run.data.metrics[metric],
        )

    def set_champion_alias(self, *, version: str) -> None:
        """
        Give the champion alias to a model version.

        Args:
            version: Registry version that becomes the champion.
        """
        self._mlflow_client.set_registered_model_alias(
            name=self._mlflow_settings.registered_model_name,
            alias=self._mlflow_settings.champion_alias,
            version=version,
        )
        logger.info("Model version %s is now the champion.", version)

    def load_champion_model(self) -> LogisticRegression:
        """
        Load the model that currently has the champion alias.

        Returns:
            The champion model.
        """
        mlflow_settings = self._mlflow_settings
        return mlflow.sklearn.load_model(
            f"models:/{mlflow_settings.registered_model_name}@{mlflow_settings.champion_alias}"
        )
