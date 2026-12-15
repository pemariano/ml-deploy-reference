"""
config.py — Central settings shared by the training, storage and serving code.

Values that depend on the environment are read from environment variables, with
defaults that work on a laptop without AWS. A detail that only one module uses (for
example the search space of the hyperparameters) stays in that module.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ModelStoreLayout:
    """
    Names of the objects that form the contract between training and serving.

    Training writes one immutable model file per version and a small pointer that
    names the champion. Serving reads the pointer and loads the file it names. The
    same layout is used by the S3 store and by the local store.
    """

    prefix: str = "models"
    model_file_name: str = "model.joblib"
    pointer_file_name: str = "champion.json"

    def model_key(self, *, version: str) -> str:
        """
        Build the key of the model file of a given version.

        Args:
            version: Model version, for example "3".

        Returns:
            The key, for example "models/v3/model.joblib".
        """
        return f"{self.prefix}/v{version}/{self.model_file_name}"

    @property
    def pointer_key(self) -> str:
        """Key of the pointer to the champion, for example "models/champion.json"."""
        return f"{self.prefix}/{self.pointer_file_name}"


@dataclass(frozen=True)
class MlflowSettings:
    """
    Settings of the MLflow tracking and of the Model Registry.

    Attributes:
        experiment_name: MLflow experiment that holds the candidate runs.
        registered_model_name: Name of the model in the MLflow Model Registry.
        champion_alias: Registry alias given to the best model.
        selection_metric: Metric that decides the champion (higher is better).
        version_tag: Run tag that stores the registry version of the run's model.
    """

    experiment_name: str = "ml-deploy-reference"
    registered_model_name: str = "ml-deploy-reference"
    champion_alias: str = "champion"
    selection_metric: str = "roc_auc"
    version_tag: str = "registered_model_version"

    @classmethod
    def from_env(cls) -> "MlflowSettings":
        """
        Build the settings from environment variables.

        Variables: MLFLOW_EXPERIMENT_NAME and MLFLOW_MODEL_NAME. A variable that is
        not set, or is empty, keeps the default of the field.

        Returns:
            The settings.
        """
        defaults = cls()
        return cls(
            experiment_name=os.getenv("MLFLOW_EXPERIMENT_NAME")
            or defaults.experiment_name,
            registered_model_name=os.getenv("MLFLOW_MODEL_NAME")
            or defaults.registered_model_name,
        )


@dataclass(frozen=True)
class ModelStoreSettings:
    """
    Settings of the model store, used by training (publish) and serving (load).

    Attributes:
        model_store_uri: Where champions are published and loaded from. Either
            "s3://<bucket>", "file:///absolute/path" or a plain folder path.
        model_cache_dir: Folder where the S3 store keeps the downloaded model.
        layout: Names of the objects inside the model store.
    """

    model_store_uri: str = "model_store"
    model_cache_dir: Path = Path("/tmp/champion")
    layout: ModelStoreLayout = field(default_factory=ModelStoreLayout)

    @classmethod
    def from_env(cls) -> "ModelStoreSettings":
        """
        Build the settings from environment variables.

        Variables: MODEL_STORE_URI, MODEL_CACHE_DIR and MODELS_PREFIX. A variable that
        is not set, or is empty, keeps the default of the field.

        Returns:
            The settings.
        """
        defaults = cls()
        return cls(
            model_store_uri=os.getenv("MODEL_STORE_URI") or defaults.model_store_uri,
            model_cache_dir=Path(
                os.getenv("MODEL_CACHE_DIR") or defaults.model_cache_dir
            ),
            layout=ModelStoreLayout(
                prefix=os.getenv("MODELS_PREFIX") or defaults.layout.prefix
            ),
        )
