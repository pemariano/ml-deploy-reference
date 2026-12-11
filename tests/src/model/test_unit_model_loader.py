"""
tests/src/model/test_unit_model_loader.py — Unit tests for the model loader.

Run with:
    uv run pytest tests/src/model/test_unit_model_loader.py -v
"""

from unittest.mock import MagicMock, create_autospec

import pytest

from src.model.loader import ModelLoader
from src.storage.model_store_interface import ModelStoreInterface


@pytest.fixture
def store():
    return create_autospec(ModelStoreInterface, instance=True)


@pytest.fixture
def loader(store):
    return ModelLoader(model_store=store)


class TestLoad:
    def test_given_a_store_when_loading_then_returns_the_champion_it_fetches(
        self, loader, store
    ):
        champion = loader.load_champion()

        assert champion is store.fetch_champion.return_value

    def test_given_a_loaded_champion_when_loading_again_then_does_not_fetch_again(
        self, loader, store
    ):
        first = loader.load_champion()
        second = loader.load_champion()

        assert first is second
        store.fetch_champion.assert_called_once_with()

    def test_given_a_failing_store_when_loading_then_propagates_the_error_and_does_not_cache_it(
        self, loader, store
    ):
        recovered_champion = MagicMock()
        store.fetch_champion.side_effect = [
            RuntimeError("store is down"),
            recovered_champion,
        ]

        with pytest.raises(RuntimeError, match="store is down"):
            loader.load_champion()

        assert loader.load_champion() is recovered_champion
        assert store.fetch_champion.call_count == 2


class TestClearCache:
    def test_given_a_loaded_champion_when_clearing_the_cache_then_the_next_load_fetches_again(
        self, loader, store
    ):
        loader.load_champion()

        loader.clear_cache()
        loader.load_champion()

        assert store.fetch_champion.call_count == 2
