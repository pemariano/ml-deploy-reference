"""
factory.py — Chooses the model store from the store URI in the settings.
"""

from pathlib import Path
from urllib.parse import urlparse

import boto3

from src.config import ModelStoreSettings
from src.storage.local_model_store import LocalModelStore
from src.storage.model_store_interface import ModelStoreInterface
from src.storage.s3_model_store import S3ModelStore


def build_store(*, model_store_settings: ModelStoreSettings) -> ModelStoreInterface:
    """
    Build the model store that the store URI of the settings points to.

    Supported URIs: "s3://<bucket>", "file:///absolute/path" and a plain folder
    path (relative or absolute).

    Args:
        model_store_settings: Settings that hold the store URI, the layout and the cache folder.

    Returns:
        An S3 store or a local store.

    Raises:
        ValueError: If the URI uses a scheme that is not supported.
    """
    uri = model_store_settings.model_store_uri
    parsed = urlparse(uri)

    if parsed.scheme == "s3":
        return S3ModelStore(
            s3_client=boto3.client("s3"),
            bucket=parsed.netloc,
            layout=model_store_settings.layout,
            cache_dir=model_store_settings.model_cache_dir,
        )

    if parsed.scheme == "file":
        return LocalModelStore(
            root=Path(parsed.path), layout=model_store_settings.layout
        )

    if parsed.scheme == "":
        return LocalModelStore(root=Path(uri), layout=model_store_settings.layout)

    raise ValueError(f"Unsupported model store URI: {uri}")
