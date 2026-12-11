"""
tests/src/storage/test_unit_s3_model_store.py — Unit tests for the S3 model store.

Run with:
    uv run pytest tests/src/storage/test_unit_s3_model_store.py -v
"""

import io
import json
from unittest.mock import MagicMock

import joblib
import numpy as np
import pytest
from botocore.exceptions import ClientError

from src.config import ModelStoreLayout
from src.storage.champion_handler import ChampionNotFoundError, ChampionPointer
from src.storage.s3_model_store import S3ModelStore

BUCKET = "models-bucket"


def make_client_error(code):
    """Build the error boto3 raises when S3 answers with the given error code."""
    return ClientError({"Error": {"Code": code, "Message": "S3 error"}}, "GetObject")


@pytest.fixture
def s3_client():
    return MagicMock()


@pytest.fixture
def store(s3_client, tmp_path):
    return S3ModelStore(
        s3_client=s3_client,
        bucket=BUCKET,
        layout=ModelStoreLayout(),
        cache_dir=tmp_path / "cache",
    )


class TestPublish:
    def test_given_a_model_when_publishing_then_uploads_a_loadable_file_under_a_versioned_key(
        self, store, s3_client, trained_model
    ):
        uploaded_models = []

        def capture_upload(*, Filename, Bucket, Key):
            uploaded_models.append((Bucket, Key, joblib.load(Filename)))

        s3_client.upload_file.side_effect = capture_upload

        store.publish(model=trained_model, version="3")

        bucket, key, model = uploaded_models[0]
        assert (bucket, key) == (BUCKET, "models/v3/model.joblib")
        assert model.n_features_in_ == trained_model.n_features_in_

    def test_given_run_metadata_when_publishing_then_writes_the_pointer_with_it(
        self, store, s3_client, trained_model
    ):
        pointer = store.publish(
            model=trained_model,
            version="3",
            run_id="run-abc",
            metric_name="roc_auc",
            metric_value=0.93,
        )

        s3_client.put_object.assert_called_once()
        call = s3_client.put_object.call_args.kwargs
        assert call["Bucket"] == BUCKET
        assert call["Key"] == "models/champion.json"
        assert call["ContentType"] == "application/json"
        assert json.loads(call["Body"]) == {
            "version": "3",
            "key": "models/v3/model.joblib",
            "run_id": "run-abc",
            "metric_name": "roc_auc",
            "metric_value": 0.93,
        }
        assert pointer == ChampionPointer.from_json(call["Body"])

    def test_given_a_model_when_publishing_then_uploads_the_model_before_the_pointer(
        self, store, s3_client, trained_model
    ):
        store.publish(model=trained_model, version="3")

        called_methods = [mock_call[0] for mock_call in s3_client.mock_calls]
        assert called_methods == ["upload_file", "put_object"]


class TestFetch:
    @pytest.fixture(autouse=True)
    def pointer_in_bucket(self, s3_client, trained_model):
        pointer = ChampionPointer(version="3", key="models/v3/model.joblib")
        s3_client.get_object.return_value = {
            "Body": io.BytesIO(pointer.to_json().encode("utf-8"))
        }

        def fake_download(*, Bucket, Key, Filename):
            joblib.dump(trained_model, Filename)

        s3_client.download_file.side_effect = fake_download

    def test_given_a_pointer_when_fetching_then_downloads_the_file_it_names_into_the_cache(
        self, store, s3_client, tmp_path
    ):
        store.fetch_champion()

        s3_client.get_object.assert_called_once_with(
            Bucket=BUCKET, Key="models/champion.json"
        )
        s3_client.download_file.assert_called_once_with(
            Bucket=BUCKET,
            Key="models/v3/model.joblib",
            Filename=str(tmp_path / "cache" / "model.joblib"),
        )

    def test_given_a_pointer_when_fetching_then_returns_the_loaded_model_and_pointer(
        self, store, trained_model
    ):
        champion = store.fetch_champion()

        sample = np.array([[1.0, 2.0, 3.0, 4.0]])
        np.testing.assert_array_equal(
            champion.estimator.predict_proba(sample),
            trained_model.predict_proba(sample),
        )
        assert champion.version == "3"

    def test_given_no_pointer_in_bucket_when_fetching_then_raises_champion_not_found(
        self, store, s3_client
    ):
        s3_client.get_object.side_effect = make_client_error("NoSuchKey")

        with pytest.raises(ChampionNotFoundError, match="Run the training step first"):
            store.fetch_champion()

        s3_client.download_file.assert_not_called()

    def test_given_access_denied_when_fetching_then_propagates_the_client_error(
        self, store, s3_client
    ):
        s3_client.get_object.side_effect = make_client_error("AccessDenied")

        with pytest.raises(ClientError):
            store.fetch_champion()
