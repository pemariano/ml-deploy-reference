"""
s3_model_store.py — Model store that keeps the models in an S3 bucket.

Training publishes with `publish` and the Lambda function loads with `fetch_champion`.
"""

import logging
import tempfile
from pathlib import Path

import joblib
from botocore.client import BaseClient
from botocore.exceptions import ClientError
from sklearn.linear_model import LogisticRegression

from src.config import ModelStoreLayout
from src.storage.champion_handler import (
    ChampionModel,
    ChampionNotFoundError,
    ChampionPointer,
)
from src.storage.model_store_interface import ModelStoreInterface

logger = logging.getLogger()


class S3ModelStore(ModelStoreInterface):
    """Stores the champion model in an S3 bucket."""

    def __init__(
        self,
        *,
        s3_client: BaseClient,
        bucket: str,
        layout: ModelStoreLayout,
        cache_dir: Path,
    ) -> None:
        """
        Create the store.

        Args:
            s3_client: Boto3 S3 client.
            bucket: Name of the bucket that holds the models.
            layout: Names of the objects inside the bucket.
            cache_dir: Local folder where `fetch_champion` downloads the model file.
        """
        self._s3_client = s3_client
        self._bucket = bucket
        self._layout = layout
        self._cache_dir = cache_dir

    def publish(
        self,
        *,
        model: LogisticRegression,
        version: str,
        run_id: str | None = None,
        metric_name: str | None = None,
        metric_value: float | None = None,
    ) -> ChampionPointer:
        """
        Upload the model file and then the pointer that makes it the champion.

        Writing a single S3 object is atomic, so a reader never sees a pointer to
        a half-uploaded model, and a rollback is just a pointer to an older version.

        Args:
            model: The trained model.
            version: Version of the model.
            run_id: MLflow run that produced the model.
            metric_name: Metric that was used to choose the champion.
            metric_value: Value of that metric for the champion.

        Returns:
            The pointer that was written.
        """
        pointer = ChampionPointer(
            version=version,
            key=self._layout.model_key(version=version),
            run_id=run_id,
            metric_name=metric_name,
            metric_value=metric_value,
        )

        with tempfile.TemporaryDirectory() as temporary_directory:
            model_path = Path(temporary_directory) / self._layout.model_file_name
            joblib.dump(model, model_path)
            logger.info("Uploading model to s3://%s/%s", self._bucket, pointer.key)
            self._s3_client.upload_file(
                Filename=str(model_path), Bucket=self._bucket, Key=pointer.key
            )

        logger.info("Pointing the champion to version %s", version)
        self._s3_client.put_object(
            Bucket=self._bucket,
            Key=self._layout.pointer_key,
            Body=pointer.to_json().encode("utf-8"),
            ContentType="application/json",
        )
        return pointer

    def fetch_champion(self) -> ChampionModel:
        """
        Read the pointer, download the model file it names and load it.

        Returns:
            The champion model and its pointer.

        Raises:
            ChampionNotFoundError: If the bucket has no champion pointer.
        """
        pointer = self._read_pointer()

        destination = self._cache_dir / self._layout.model_file_name
        destination.parent.mkdir(parents=True, exist_ok=True)
        logger.info("Downloading s3://%s/%s", self._bucket, pointer.key)
        self._s3_client.download_file(
            Bucket=self._bucket, Key=pointer.key, Filename=str(destination)
        )
        return ChampionModel(estimator=joblib.load(destination), pointer=pointer)

    def _read_pointer(self) -> ChampionPointer:
        """
        Read and parse the champion pointer from the bucket.

        Returns:
            The pointer.

        Raises:
            ChampionNotFoundError: If the bucket has no champion pointer.
        """
        try:
            response = self._s3_client.get_object(
                Bucket=self._bucket, Key=self._layout.pointer_key
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == "NoSuchKey":
                raise ChampionNotFoundError(
                    f"No champion found at s3://{self._bucket}/"
                    f"{self._layout.pointer_key}. Run the training step first."
                ) from error
            raise
        return ChampionPointer.from_json(response["Body"].read())
