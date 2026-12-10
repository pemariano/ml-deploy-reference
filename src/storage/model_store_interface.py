"""
model_store_interface.py — What every model store has in common.

A model store is where training publishes the champion model and where serving
loads it from. The code that trains and the code that serves only know this
interface, so it does not matter whether the models live in S3 or in a folder.
"""

from abc import ABC, abstractmethod

from sklearn.linear_model import LogisticRegression

from src.storage.champion_handler import ChampionModel, ChampionPointer


class ModelStoreInterface(ABC):
    """Interface of the place where champion models are published and loaded."""

    @abstractmethod
    def publish(
        self,
        *,
        model: LogisticRegression,
        version: str,
        run_id: str | None = None,
        metric_name: str | None = None,
        metric_value: float | None = None,
    ) -> ChampionPointer:
        """
        Store a model as an immutable version and make it the champion.

        The model file must be written before the pointer, so a reader never
        sees a pointer to a model that is not there yet.

        Args:
            model: The trained model.
            version: Version of the model.
            run_id: MLflow run that produced the model.
            metric_name: Metric that was used to choose the champion.
            metric_value: Value of that metric for the champion.

        Returns:
            The pointer that was written.
        """

    @abstractmethod
    def fetch_champion(self) -> ChampionModel:
        """
        Load the current champion.

        Returns:
            The champion model and its pointer.

        Raises:
            ChampionNotFoundError: If the store has no champion yet.
        """
