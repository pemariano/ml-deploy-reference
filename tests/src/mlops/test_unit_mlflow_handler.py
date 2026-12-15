"""
tests/src/mlops/test_unit_mlflow_handler.py — Unit tests for the MLflow handler.

These tests use a real MLflow store (SQLite in a temporary folder). The runs are
logged once for the whole module, because every run registers a model, which is slow.

Run with:
    uv run pytest tests/src/mlops/test_unit_mlflow_handler.py -v
"""

from types import SimpleNamespace
from unittest.mock import create_autospec

import pytest
from mlflow import MlflowClient
from sklearn.linear_model import LogisticRegression

from src.config import MlflowSettings
from src.mlops.mlflow_handler import MlflowHandler, NoRunsFoundError
from src.model.classifier_model import fit_classifier
from src.model.dataset import build_dataset

ROC_AUC_VALUES = [0.60, 0.90, 0.70]


def use_mlflow_store(monkeypatch, folder):
    """Point MLflow to a SQLite file in a temporary folder, away from the repo."""
    monkeypatch.chdir(folder)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{folder / 'mlflow.db'}")


@pytest.fixture(scope="module")
def logged(tmp_path_factory):
    """A store with three runs logged, each with a different roc_auc."""
    folder = tmp_path_factory.mktemp("mlflow")
    with pytest.MonkeyPatch.context() as monkeypatch:
        use_mlflow_store(monkeypatch, folder)
        handler = MlflowHandler(mlflow_settings=MlflowSettings())
        data = build_dataset(seed=0)
        model = fit_classifier(X=data.X_train, y=data.y_train)

        runs = [
            handler.log_run(
                run_name=f"candidate-{index}",
                params={"C": 1.0, "class_weight": None},
                metrics={"roc_auc": roc_auc, "accuracy": 0.5},
                model=model,
                sample_input=data.X_train,
            )
            for index, roc_auc in enumerate(ROC_AUC_VALUES)
        ]
        yield SimpleNamespace(
            handler=handler,
            runs=runs,
            client=MlflowClient(),
            mlflow_settings=MlflowSettings(),
        )


@pytest.fixture
def empty_store(tmp_path, monkeypatch):
    """An MLflow store with no experiment at all."""
    use_mlflow_store(monkeypatch, tmp_path)
    return MlflowHandler(mlflow_settings=MlflowSettings())


class TestLogRun:
    def test_given_candidates_when_logging_then_returns_a_distinct_run_id_and_version_for_each(
        self, logged
    ):
        assert len({run.run_id for run in logged.runs}) == 3
        assert [run.version for run in logged.runs] == ["1", "2", "3"]

    def test_given_a_candidate_when_logging_then_records_its_params_and_metrics(
        self, logged
    ):
        run = logged.client.get_run(logged.runs[1].run_id)

        assert run.data.params == {"C": "1.0", "class_weight": "None"}
        assert run.data.metrics == {"roc_auc": 0.90, "accuracy": 0.5}
        assert run.info.run_name == "candidate-1"

    def test_given_a_candidate_when_logging_then_tags_the_run_with_its_registry_version(
        self, logged
    ):
        run = logged.client.get_run(logged.runs[2].run_id)

        assert run.data.tags[logged.mlflow_settings.version_tag] == "3"

    def test_given_candidates_when_logging_then_registers_one_model_version_per_run(
        self, logged
    ):
        versions = logged.client.search_model_versions(
            f"name='{logged.mlflow_settings.registered_model_name}'"
        )

        assert sorted(str(version.version) for version in versions) == ["1", "2", "3"]


class TestMlflowClientInjection:
    def test_given_an_injected_client_when_setting_the_alias_then_uses_that_client(
        self,
    ):
        mock_client = create_autospec(MlflowClient, instance=True)
        handler = MlflowHandler(
            mlflow_settings=MlflowSettings(), mlflow_client=mock_client
        )

        handler.set_champion_alias(version="7")

        mock_client.set_registered_model_alias.assert_called_once_with(
            name=MlflowSettings().registered_model_name,
            alias=MlflowSettings().champion_alias,
            version="7",
        )


class TestFindBestRun:
    def test_given_runs_with_different_metrics_when_finding_the_best_then_returns_the_highest_roc_auc(
        self, logged
    ):
        best = logged.handler.find_best_run()

        assert best.run_id == logged.runs[1].run_id
        assert best.version == "2"
        assert best.metric_name == "roc_auc"
        assert best.metric_value == 0.90

    def test_given_no_experiment_when_finding_the_best_then_raises_no_runs_found(
        self, empty_store
    ):
        with pytest.raises(NoRunsFoundError, match="does not exist"):
            empty_store.find_best_run()

    def test_given_an_experiment_without_runs_when_finding_the_best_then_raises_no_runs_found(
        self, empty_store
    ):
        MlflowClient().create_experiment(MlflowSettings().experiment_name)

        with pytest.raises(NoRunsFoundError, match="has no runs"):
            empty_store.find_best_run()

    def test_given_only_a_failed_run_with_metrics_when_finding_the_best_then_ignores_it(
        self, empty_store
    ):
        client = MlflowClient()
        experiment_id = client.create_experiment(MlflowSettings().experiment_name)
        failed_run = client.create_run(experiment_id)
        client.log_metric(failed_run.info.run_id, "roc_auc", 0.99)
        client.set_terminated(failed_run.info.run_id, status="FAILED")

        with pytest.raises(NoRunsFoundError, match="has no runs"):
            empty_store.find_best_run()


class TestChampionAlias:
    def test_given_a_version_when_setting_the_champion_alias_then_the_registry_resolves_it(
        self, logged
    ):
        logged.handler.set_champion_alias(version="2")

        champion = logged.client.get_model_version_by_alias(
            logged.mlflow_settings.registered_model_name,
            logged.mlflow_settings.champion_alias,
        )
        assert str(champion.version) == "2"

    def test_given_a_champion_alias_when_loading_the_champion_model_then_returns_a_fitted_model(
        self, logged
    ):
        logged.handler.set_champion_alias(version="2")

        model = logged.handler.load_champion_model()

        assert isinstance(model, LogisticRegression)
        assert model.n_features_in_ == 4
