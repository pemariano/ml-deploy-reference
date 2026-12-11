"""
tests/src/test_unit_config.py — Unit tests for the central settings.

Run with:
    uv run pytest tests/src/test_unit_config.py -v
"""

from pathlib import Path

import pytest

from src.config import MlflowSettings, ModelStoreLayout, ModelStoreSettings

MLFLOW_ENV_VARS = ["MLFLOW_EXPERIMENT_NAME", "MLFLOW_MODEL_NAME"]
MODEL_STORE_ENV_VARS = ["MODEL_STORE_URI", "MODEL_CACHE_DIR", "MODELS_PREFIX"]


@pytest.fixture
def clean_env(monkeypatch):
    """Remove every variable that the settings read."""
    for name in MLFLOW_ENV_VARS + MODEL_STORE_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


class TestModelStoreLayout:
    def test_given_default_layout_when_building_keys_then_they_sit_under_the_prefix(
        self,
    ):
        layout = ModelStoreLayout()

        assert layout.model_key(version="3") == "models/v3/model.joblib"
        assert layout.pointer_key == "models/champion.json"

    def test_given_custom_prefix_when_building_keys_then_they_use_it(self):
        layout = ModelStoreLayout(prefix="artifacts/models")

        assert layout.model_key(version="1") == "artifacts/models/v1/model.joblib"
        assert layout.pointer_key == "artifacts/models/champion.json"


class TestMlflowSettings:
    def test_given_no_variables_when_reading_the_environment_then_returns_the_defaults(
        self, clean_env
    ):
        assert MlflowSettings.from_env() == MlflowSettings()

    def test_given_variables_when_reading_the_environment_then_overrides_the_fields(
        self, clean_env, monkeypatch
    ):
        monkeypatch.setenv("MLFLOW_EXPERIMENT_NAME", "my-experiment")
        monkeypatch.setenv("MLFLOW_MODEL_NAME", "my-model")

        mlflow_settings = MlflowSettings.from_env()

        assert mlflow_settings.experiment_name == "my-experiment"
        assert mlflow_settings.registered_model_name == "my-model"
        assert mlflow_settings.champion_alias == "champion"

    @pytest.mark.parametrize("name", MLFLOW_ENV_VARS)
    def test_given_an_empty_variable_when_reading_the_environment_then_keeps_the_default(
        self, clean_env, monkeypatch, name
    ):
        monkeypatch.setenv(name, "")

        assert MlflowSettings.from_env() == MlflowSettings()


class TestModelStoreSettings:
    def test_given_no_variables_when_reading_the_environment_then_returns_the_defaults(
        self, clean_env
    ):
        assert ModelStoreSettings.from_env() == ModelStoreSettings()

    def test_given_variables_when_reading_the_environment_then_overrides_the_fields(
        self, clean_env, monkeypatch
    ):
        monkeypatch.setenv("MODEL_STORE_URI", "s3://my-bucket")
        monkeypatch.setenv("MODEL_CACHE_DIR", "/tmp/cache")
        monkeypatch.setenv("MODELS_PREFIX", "custom")

        model_store_settings = ModelStoreSettings.from_env()

        assert model_store_settings.model_store_uri == "s3://my-bucket"
        assert model_store_settings.model_cache_dir == Path("/tmp/cache")
        assert model_store_settings.layout.prefix == "custom"
        assert model_store_settings.layout.model_file_name == "model.joblib"

    @pytest.mark.parametrize("name", MODEL_STORE_ENV_VARS)
    def test_given_an_empty_variable_when_reading_the_environment_then_keeps_the_default(
        self, clean_env, monkeypatch, name
    ):
        monkeypatch.setenv(name, "")

        assert ModelStoreSettings.from_env() == ModelStoreSettings()
