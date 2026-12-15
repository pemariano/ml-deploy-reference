"""
local_model_store.py — Model store that keeps the models in a folder on disk.

It uses the same layout as the S3 store, so a champion promoted locally can be
copied to a bucket as it is, and the container can be tested without AWS.
"""

import logging
from pathlib import Path

import joblib
from sklearn.linear_model import LogisticRegression

from src.config import ModelStoreLayout
from src.storage.champion_handler import (
    ChampionModel,
    ChampionNotFoundError,
    ChampionPointer,
)
from src.storage.model_store_interface import ModelStoreInterface

logger = logging.getLogger()


class LocalModelStore(ModelStoreInterface):
    """Stores the champion model in a folder."""

    def __init__(self, *, root: Path, layout: ModelStoreLayout) -> None:
        """
        Create the store.

        Args:
            root: Folder that holds the models.
            layout: Names of the objects inside the folder.
        """
        self._root = root
        self._layout = layout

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
        Write the model file and then the pointer that makes it the champion.

        The pointer is written to a temporary file and renamed, so it is replaced
        in one step.

        Args:
            model: The trained model.
            version: Version of the model.
            run_id: MLflow run that produced the model.
            metric_name: Metric that was used to choose the champion.
            metric_value: Value of that metric for the champion.

        Returns:
            The pointer that was written.
        """
        pointer = ChampionPointer(
            version=version,
            key=self._layout.model_key(version=version),
            run_id=run_id,
            metric_name=metric_name,
            metric_value=metric_value,
        )

        model_path = self._root / pointer.key
        model_path.parent.mkdir(parents=True, exist_ok=True)
        logger.info("Writing model to %s", model_path)
        joblib.dump(model, model_path)

        pointer_path = self._root / self._layout.pointer_key
        temporary_path = pointer_path.with_suffix(".tmp")
        temporary_path.write_text(pointer.to_json())
        temporary_path.replace(pointer_path)
        logger.info("Champion is now version %s", version)
        return pointer

    def fetch_champion(self) -> ChampionModel:
        """
        Read the pointer and load the model file it names.

        Returns:
            The champion model and its pointer.

        Raises:
            ChampionNotFoundError: If the folder has no champion pointer.
        """
        pointer_path = self._root / self._layout.pointer_key
        if not pointer_path.exists():
            raise ChampionNotFoundError(
                f"No champion found at {pointer_path}. Run the training step first."
            )

        pointer = ChampionPointer.from_json(pointer_path.read_text())
        estimator = joblib.load(self._root / pointer.key)
        return ChampionModel(estimator=estimator, pointer=pointer)
