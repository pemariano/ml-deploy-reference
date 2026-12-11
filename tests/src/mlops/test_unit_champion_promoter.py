"""
tests/src/mlops/test_unit_champion_promoter.py — Unit tests for the champion promoter.

Run with:
    uv run pytest tests/src/mlops/test_unit_champion_promoter.py -v
"""

from unittest.mock import create_autospec

import pytest

from src.mlops.mlflow_handler import MlflowHandler, NoRunsFoundError, RunSummary
from src.mlops.model_promotion import ChampionPromoter
from src.storage.model_store_interface import ModelStoreInterface

BEST_RUN = RunSummary(
    run_id="run-abc", version="3", metric_name="roc_auc", metric_value=0.93
)


@pytest.fixture
def handler():
    mock = create_autospec(MlflowHandler, instance=True)
    mock.find_best_run.return_value = BEST_RUN
    return mock


@pytest.fixture
def store():
    return create_autospec(ModelStoreInterface, instance=True)


@pytest.fixture
def promoter(handler, store):
    return ChampionPromoter(mlflow_handler=handler, model_store=store)


class TestPromote:
    def test_given_a_best_run_when_promoting_then_gives_its_version_the_champion_alias(
        self, promoter, handler
    ):
        promoter.promote()

        handler.set_champion_alias.assert_called_once_with(version="3")

    def test_given_a_best_run_when_promoting_then_publishes_the_champion_model_with_the_run_metadata(
        self, promoter, handler, store
    ):
        promoter.promote()

        store.publish.assert_called_once_with(
            model=handler.load_champion_model.return_value,
            version="3",
            run_id="run-abc",
            metric_name="roc_auc",
            metric_value=0.93,
        )

    def test_given_a_best_run_when_promoting_then_returns_the_pointer_of_the_store(
        self, promoter, store
    ):
        assert promoter.promote() is store.publish.return_value

    def test_given_a_best_run_when_promoting_then_sets_the_alias_before_loading_the_model(
        self, promoter, handler
    ):
        promoter.promote()

        called_methods = [mock_call[0] for mock_call in handler.mock_calls]
        assert called_methods == [
            "find_best_run",
            "set_champion_alias",
            "load_champion_model",
        ]

    def test_given_no_runs_when_promoting_then_propagates_the_error_and_publishes_nothing(
        self, promoter, handler, store
    ):
        handler.find_best_run.side_effect = NoRunsFoundError("no runs")

        with pytest.raises(NoRunsFoundError):
            promoter.promote()

        handler.set_champion_alias.assert_not_called()
        store.publish.assert_not_called()
