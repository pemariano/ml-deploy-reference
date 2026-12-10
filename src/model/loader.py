"""
loader.py — Loads the champion model once and keeps it in memory.
"""

import logging

from src.storage.champion_handler import ChampionModel
from src.storage.model_store_interface import ModelStoreInterface

logger = logging.getLogger()


class ModelLoader:
    """
    Loads the champion from a model store and caches it.

    Warm Lambda invocations (and repeated calls in the same process) reuse the
    cached model, so only a cold start reads from the store.
    """

    def __init__(self, *, model_store: ModelStoreInterface) -> None:
        """
        Create the loader.

        Args:
            model_store: Model store the champion is loaded from.
        """
        self._model_store = model_store
        self._champion: ChampionModel | None = None

    def load_champion(self) -> ChampionModel:
        """
        Return the champion, loading it from the store on the first call.

        Returns:
            The champion model.
        """
        if self._champion is None:
            self._champion = self._model_store.fetch_champion()
            logger.info("Loaded champion version %s.", self._champion.version)
        return self._champion

    def clear_cache(self) -> None:
        """Forget the cached champion, so the next `load_champion` reads the store again."""
        self._champion = None
