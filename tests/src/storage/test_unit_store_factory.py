"""
tests/src/storage/test_unit_store_factory.py — Unit tests for the model store factory.

Run with:
    uv run pytest tests/src/storage/test_unit_store_factory.py -v
"""

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

from src.config import ModelStoreSettings
from src.storage import factory as factory_module


class TestBuildStore:
    @patch.object(factory_module, "S3ModelStore", autospec=True)
    @patch.object(factory_module.boto3, "client", autospec=True)
    def test_given_an_s3_uri_when_building_the_store_then_creates_an_s3_store_for_the_bucket(
        self, mock_boto_client, mock_s3_store
    ):
        model_store_settings = replace(
            ModelStoreSettings(), model_store_uri="s3://my-bucket"
        )

        store = factory_module.build_store(model_store_settings=model_store_settings)

        mock_boto_client.assert_called_once_with("s3")
        mock_s3_store.assert_called_once_with(
            s3_client=mock_boto_client.return_value,
            bucket="my-bucket",
            layout=model_store_settings.layout,
            cache_dir=model_store_settings.model_cache_dir,
        )
        assert store is mock_s3_store.return_value

    @patch.object(factory_module, "LocalModelStore", autospec=True)
    def test_given_a_file_uri_when_building_the_store_then_creates_a_local_store_for_the_path(
        self, mock_local_store
    ):
        model_store_settings = replace(
            ModelStoreSettings(), model_store_uri="file:///var/task/model_store"
        )

        store = factory_module.build_store(model_store_settings=model_store_settings)

        mock_local_store.assert_called_once_with(
            root=Path("/var/task/model_store"), layout=model_store_settings.layout
        )
        assert store is mock_local_store.return_value

    @patch.object(factory_module, "LocalModelStore", autospec=True)
    def test_given_a_plain_folder_when_building_the_store_then_creates_a_local_store_for_it(
        self, mock_local_store
    ):
        model_store_settings = replace(
            ModelStoreSettings(), model_store_uri="model_store"
        )

        factory_module.build_store(model_store_settings=model_store_settings)

        mock_local_store.assert_called_once_with(
            root=Path("model_store"), layout=model_store_settings.layout
        )

    @pytest.mark.parametrize("uri", ["gs://bucket", "http://example.com/models"])
    def test_given_an_unsupported_scheme_when_building_the_store_then_raises_value_error(
        self, uri
    ):
        model_store_settings = replace(ModelStoreSettings(), model_store_uri=uri)

        with pytest.raises(ValueError, match="Unsupported model store URI"):
            factory_module.build_store(model_store_settings=model_store_settings)
