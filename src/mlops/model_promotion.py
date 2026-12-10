"""
model_promotion.py — Promotes the best candidate to champion and publishes it.
"""

import logging

from src.mlops.mlflow_handler import MlflowHandler
from src.storage.champion_handler import ChampionPointer
from src.storage.model_store_interface import ModelStoreInterface

logger = logging.getLogger()


class ChampionPromoter:
    """Gives the best run the champion alias and publishes its model to a store."""

    def __init__(
        self, *, mlflow_handler: MlflowHandler, model_store: ModelStoreInterface
    ) -> None:
        """
        Create the promoter.

        Args:
            mlflow_handler: Handler that finds the best run and manages the alias.
            model_store: Model store the champion is published to.
        """
        self._mlflow_handler = mlflow_handler
        self._model_store = model_store

    def promote(self) -> ChampionPointer:
        """
        Promote the best run of the experiment.

        The best run is the one with the highest selection metric among ALL runs of
        the experiment, including runs from earlier trainings. A new candidate
        therefore only takes over when it beats the current champion.

        Returns:
            The pointer written to the store.
        """
        best_run = self._mlflow_handler.find_best_run()
        self._mlflow_handler.set_champion_alias(version=best_run.version)

        model = self._mlflow_handler.load_champion_model()
        return self._model_store.publish(
            model=model,
            version=best_run.version,
            run_id=best_run.run_id,
            metric_name=best_run.metric_name,
            metric_value=best_run.metric_value,
        )
