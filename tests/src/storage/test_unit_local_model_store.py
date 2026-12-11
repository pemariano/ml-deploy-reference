"""
tests/src/storage/test_unit_local_model_store.py — Unit tests for the local model store.

Run with:
    uv run pytest tests/src/storage/test_unit_local_model_store.py -v
"""

import numpy as np
import pytest

from src.config import ModelStoreLayout
from src.storage.champion_handler import ChampionNotFoundError, ChampionPointer
from src.storage.local_model_store import LocalModelStore


@pytest.fixture
def store(tmp_path):
    return LocalModelStore(root=tmp_path / "store", layout=ModelStoreLayout())


class TestPublish:
    def test_given_a_model_when_publishing_then_leaves_no_temporary_file_behind(
        self, store, trained_model, tmp_path
    ):
        store.publish(model=trained_model, version="3")

        names = sorted(path.name for path in (tmp_path / "store" / "models").iterdir())
        assert names == ["champion.json", "v3"]

    def test_given_two_publishes_when_publishing_then_keeps_both_versions_and_points_to_the_last(
        self, store, trained_model, tmp_path
    ):
        store.publish(model=trained_model, version="1")
        store.publish(model=trained_model, version="2")

        models = tmp_path / "store" / "models"
        assert (models / "v1" / "model.joblib").is_file()
        assert (models / "v2" / "model.joblib").is_file()
        assert store.fetch_champion().version == "2"


class TestFetch:
    def test_given_a_published_model_when_fetching_then_returns_the_same_model_and_pointer(
        self, store, trained_model
    ):
        pointer = store.publish(
            model=trained_model,
            version="3",
            run_id="run-abc",
            metric_name="roc_auc",
            metric_value=0.93,
        )

        champion = store.fetch_champion()

        assert champion.pointer == pointer
        assert pointer == ChampionPointer(
            version="3",
            key="models/v3/model.joblib",
            run_id="run-abc",
            metric_name="roc_auc",
            metric_value=0.93,
        )
        sample = np.array([[1.0, 2.0, 3.0, 4.0]])
        np.testing.assert_array_equal(
            champion.estimator.predict_proba(sample),
            trained_model.predict_proba(sample),
        )

    def test_given_no_pointer_when_fetching_then_raises_champion_not_found(self, store):
        with pytest.raises(ChampionNotFoundError, match="Run the training step first"):
            store.fetch_champion()

    def test_given_a_custom_prefix_when_publishing_and_fetching_then_uses_it(
        self, tmp_path, trained_model
    ):
        store = LocalModelStore(root=tmp_path, layout=ModelStoreLayout(prefix="custom"))

        store.publish(model=trained_model, version="1")

        assert (tmp_path / "custom" / "champion.json").is_file()
        assert store.fetch_champion().version == "1"
