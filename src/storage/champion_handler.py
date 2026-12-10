"""
champion_handler.py — The records that describe a champion model.

ChampionPointer is what a model store writes (champion.json) and ChampionModel is
what it returns when serving loads the champion.
"""

import json
from dataclasses import asdict, dataclass

from sklearn.linear_model import LogisticRegression


class ChampionNotFoundError(RuntimeError):
    """Raised when the store has no champion pointer."""


@dataclass(frozen=True)
class ChampionPointer:
    """
    Small record that says which model version is the champion.

    Attributes:
        version: Model version (the MLflow registry version, or "placeholder").
        key: Key of the model file inside the store.
        run_id: MLflow run that produced the model, when there is one.
        metric_name: Metric that was used to choose the champion, when there is one.
        metric_value: Value of that metric for the champion, when there is one.
    """

    version: str
    key: str
    run_id: str | None = None
    metric_name: str | None = None
    metric_value: float | None = None

    def to_json(self) -> str:
        """Serialize the pointer to a JSON string."""
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, text: str | bytes) -> "ChampionPointer":
        """
        Build a pointer from the JSON written by `to_json`.

        Args:
            text: JSON string or bytes.

        Returns:
            The pointer.
        """
        return cls(**json.loads(text))


@dataclass(frozen=True)
class ChampionModel:
    """
    A loaded champion: the model itself and the pointer it was loaded through.

    Attributes:
        estimator: The trained model.
        pointer: The pointer that named this model.
    """

    estimator: LogisticRegression
    pointer: ChampionPointer

    @property
    def version(self) -> str:
        """Version of the champion."""
        return self.pointer.version
