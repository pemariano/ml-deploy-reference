"""
tests/src/model/test_unit_placeholder.py — Unit tests for the placeholder model.

Run with:
    uv run pytest tests/src/model/test_unit_placeholder.py -v
"""

from unittest.mock import create_autospec

from src.model import placeholder as placeholder_module
from src.storage.model_store_interface import ModelStoreInterface


class TestPublishPlaceholder:
    def test_given_a_store_when_publishing_the_placeholder_then_publishes_a_fitted_model(
        self,
    ):
        store = create_autospec(ModelStoreInterface, instance=True)

        pointer = placeholder_module.publish_placeholder(model_store=store)

        assert pointer is store.publish.return_value
        store.publish.assert_called_once()
        assert store.publish.call_args.kwargs["version"] == "placeholder"
        assert store.publish.call_args.kwargs["model"].n_features_in_ == 4
