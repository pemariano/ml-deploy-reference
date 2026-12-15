"""
tests/test_unit_cli.py — Unit tests for the CLI.

Run with:
    uv run pytest tests/test_unit_cli.py -v
"""

import json
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from click.testing import CliRunner

import cli as cli_module
from cli import cli
from src.storage.champion_handler import ChampionNotFoundError, ChampionPointer

FAKE_CHAMPION = SimpleNamespace(version="2")


@pytest.fixture
def runner():
    return CliRunner()


# ---------------------------------------------------------------------------
# Main group
# ---------------------------------------------------------------------------
class TestCliGroup:
    def test_given_help_flag_when_invoking_cli_then_lists_available_commands(
        self, runner
    ):
        result = runner.invoke(cli, ["--help"])

        assert result.exit_code == 0
        assert "train" in result.output
        assert "run-experiments" in result.output
        assert "promote" in result.output
        assert "predict" in result.output


# ---------------------------------------------------------------------------
# Command: train
# ---------------------------------------------------------------------------
class TestTrainCommand:
    @patch.object(cli_module, "build_store", autospec=True)
    @patch.object(cli_module, "publish_placeholder", autospec=True)
    def test_given_default_options_when_running_train_then_publishes_the_placeholder_to_the_default_store(
        self, mock_publish, mock_build_store, runner
    ):
        result = runner.invoke(cli, ["train"], env={"MODEL_STORE_URI": ""})

        assert result.exit_code == 0
        mock_publish.assert_called_once_with(model_store=mock_build_store.return_value)
        assert mock_build_store.call_args.kwargs[
            "model_store_settings"
        ].model_store_uri == ("model_store")

    @patch.object(cli_module, "build_store", autospec=True)
    @patch.object(cli_module, "publish_placeholder", autospec=True)
    def test_given_a_store_option_when_running_train_then_publishes_to_that_store(
        self, mock_publish, mock_build_store, runner
    ):
        result = runner.invoke(cli, ["train", "--store", "s3://my-bucket"])

        assert result.exit_code == 0
        model_store_settings = mock_build_store.call_args.kwargs["model_store_settings"]
        assert model_store_settings.model_store_uri == "s3://my-bucket"
        assert "Training model..." in result.output
        assert "Model trained and published to s3://my-bucket." in result.output


# ---------------------------------------------------------------------------
# Command: run-experiments
# ---------------------------------------------------------------------------
class TestExperimentsCommand:
    @patch.object(cli_module, "MlflowHandler", autospec=True)
    @patch.object(cli_module, "ExperimentRunner", autospec=True)
    def test_given_default_options_when_running_experiments_then_trains_three_runs_with_seed_42(
        self, mock_runner_class, mock_handler_class, runner
    ):
        mock_runner_class.return_value.run.return_value = ["a", "b", "c"]

        result = runner.invoke(cli, ["run-experiments"])

        assert result.exit_code == 0
        mock_runner_class.assert_called_once_with(
            mlflow_handler=mock_handler_class.return_value
        )
        mock_runner_class.return_value.run.assert_called_once_with(n_runs=3, seed=42)

    @patch.object(cli_module, "MlflowHandler", autospec=True)
    @patch.object(cli_module, "ExperimentRunner", autospec=True)
    def test_given_custom_options_when_running_experiments_then_forwards_them(
        self, mock_runner_class, mock_handler_class, runner
    ):
        mock_runner_class.return_value.run.return_value = ["a"]

        result = runner.invoke(cli, ["run-experiments", "--runs", "5", "--seed", "1"])

        assert result.exit_code == 0
        mock_runner_class.return_value.run.assert_called_once_with(n_runs=5, seed=1)
        assert "Training 5 candidate models..." in result.output
        assert "Logged 1 runs to MLflow." in result.output

    @patch.object(cli_module, "MlflowHandler", autospec=True)
    @patch.object(cli_module, "ExperimentRunner", autospec=True)
    def test_given_zero_runs_when_running_experiments_then_fails_and_skips_training(
        self, mock_runner_class, mock_handler_class, runner
    ):
        result = runner.invoke(cli, ["run-experiments", "--runs", "0"])

        assert result.exit_code == 2
        mock_runner_class.return_value.run.assert_not_called()


# ---------------------------------------------------------------------------
# Command: promote
# ---------------------------------------------------------------------------
class TestPromoteCommand:
    POINTER = ChampionPointer(version="2", key="models/v2/model.joblib", run_id="r")

    @patch.object(cli_module, "build_store", autospec=True)
    @patch.object(cli_module, "MlflowHandler", autospec=True)
    @patch.object(cli_module, "ChampionPromoter", autospec=True)
    def test_given_a_store_option_when_running_promote_then_promotes_into_that_store(
        self, mock_promoter_class, mock_handler_class, mock_build_store, runner
    ):
        mock_promoter_class.return_value.promote.return_value = self.POINTER

        result = runner.invoke(cli, ["promote", "--store", "s3://models-bucket"])

        assert result.exit_code == 0
        model_store_settings = mock_build_store.call_args.kwargs["model_store_settings"]
        assert model_store_settings.model_store_uri == "s3://models-bucket"
        mock_promoter_class.assert_called_once_with(
            mlflow_handler=mock_handler_class.return_value,
            model_store=mock_build_store.return_value,
        )

    @patch.object(cli_module, "build_store", autospec=True)
    @patch.object(cli_module, "MlflowHandler", autospec=True)
    @patch.object(cli_module, "ChampionPromoter", autospec=True)
    def test_given_model_store_uri_env_var_when_running_promote_then_uses_it(
        self, mock_promoter_class, mock_handler_class, mock_build_store, runner
    ):
        mock_promoter_class.return_value.promote.return_value = self.POINTER

        result = runner.invoke(cli, ["promote"], env={"MODEL_STORE_URI": "from-env"})

        assert result.exit_code == 0
        model_store_settings = mock_build_store.call_args.kwargs["model_store_settings"]
        assert model_store_settings.model_store_uri == "from-env"

    @patch.object(cli_module, "build_store", autospec=True)
    @patch.object(cli_module, "MlflowHandler", autospec=True)
    @patch.object(cli_module, "ChampionPromoter", autospec=True)
    def test_given_a_pointer_when_running_promote_then_outputs_it_as_indented_json(
        self, mock_promoter_class, mock_handler_class, mock_build_store, runner
    ):
        mock_promoter_class.return_value.promote.return_value = self.POINTER

        result = runner.invoke(cli, ["promote"])

        assert result.output.strip() == json.dumps(asdict(self.POINTER), indent=2)


# ---------------------------------------------------------------------------
# Command: predict
# ---------------------------------------------------------------------------
class TestPredictCommand:
    @pytest.fixture(autouse=True)
    def fake_champion(self):
        """Replace the store and the loader, so no model is read from anywhere."""
        with (
            patch.object(cli_module, "build_store", autospec=True) as mock_build_store,
            patch.object(cli_module, "ModelLoader", autospec=True) as mock_loader_class,
        ):
            mock_loader_class.return_value.load_champion.return_value = FAKE_CHAMPION
            self.mock_build_store = mock_build_store
            self.mock_loader = mock_loader_class.return_value
            yield

    def test_given_a_store_option_when_running_predict_then_loads_the_champion_from_it(
        self, runner
    ):
        with patch.object(cli_module, "model_predict", autospec=True, return_value={}):
            runner.invoke(
                cli, ["predict", "--features", "1,2", "--store", "s3://my-bucket"]
            )

        model_store_settings = self.mock_build_store.call_args.kwargs[
            "model_store_settings"
        ]
        assert model_store_settings.model_store_uri == "s3://my-bucket"

    def test_given_model_result_when_running_predict_then_outputs_indented_json(
        self, runner
    ):
        fake_result = {"prediction": 1, "probability": 0.87}

        with patch.object(
            cli_module, "model_predict", autospec=True, return_value=fake_result
        ):
            result = runner.invoke(cli, ["predict", "--features", "1,2,3,4"])

        assert json.loads(result.output) == fake_result
        # indent=2 -> multiline output
        assert result.output.strip() == json.dumps(fake_result, indent=2)

    @pytest.mark.parametrize(
        "raw_features, expected",
        [
            (" 1 , 2.5 ,  -4.2 ", [1.0, 2.5, -4.2]),
            ("1e3,2e-2", [1000.0, 0.02]),
        ],
    )
    def test_given_numeric_feature_string_when_running_predict_then_parses_values_as_floats(
        self, runner, raw_features, expected
    ):
        with patch.object(
            cli_module, "model_predict", autospec=True, return_value={"ok": True}
        ) as mock_predict:
            result = runner.invoke(cli, ["predict", "--features", raw_features])

        assert result.exit_code == 0
        mock_predict.assert_called_once_with(champion=FAKE_CHAMPION, features=expected)

    @pytest.mark.parametrize(
        "raw_features",
        [
            "1.0,abc",
            "1.0,,3.0",
            "",
        ],
    )
    def test_given_non_numeric_features_when_running_predict_then_fails_with_bad_parameter_and_skips_model(
        self, runner, raw_features
    ):
        with patch.object(cli_module, "model_predict", autospec=True) as mock_predict:
            result = runner.invoke(cli, ["predict", "--features", raw_features])

        assert result.exit_code == 2
        assert "All features must be numeric values" in result.output
        mock_predict.assert_not_called()

    def test_given_champion_is_missing_when_running_predict_then_propagates_exception(
        self, runner
    ):
        self.mock_loader.load_champion.side_effect = ChampionNotFoundError("none")

        result = runner.invoke(cli, ["predict", "--features", "1,2,3,4"])

        assert result.exit_code != 0
        assert isinstance(result.exception, ChampionNotFoundError)
