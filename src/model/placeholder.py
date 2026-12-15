"""
placeholder.py — Publishes a placeholder champion, so the container works without AWS.

The Docker image runs this module at build time. Local runs and CI use the image as
it is, with no MLflow server and no bucket.
"""

import logging

from src.config import ModelStoreSettings
from src.model.classifier_model import fit_classifier
from src.model.dataset import build_dataset
from src.storage.champion_handler import ChampionPointer
from src.storage.factory import build_store
from src.storage.model_store_interface import ModelStoreInterface

logger = logging.getLogger()

PLACEHOLDER_VERSION = "placeholder"
PLACEHOLDER_SEED = 0


def publish_placeholder(*, model_store: ModelStoreInterface) -> ChampionPointer:
    """
    Train a model with default hyperparameters and publish it as the champion.

    Args:
        model_store: Model store the placeholder is published to.

    Returns:
        The pointer that was written.
    """
    logger.info("Training the placeholder model...")
    dataset = build_dataset(seed=PLACEHOLDER_SEED)
    model = fit_classifier(X=dataset.X_train, y=dataset.y_train)
    return model_store.publish(model=model, version=PLACEHOLDER_VERSION)


if __name__ == "__main__":
    publish_placeholder(
        model_store=build_store(model_store_settings=ModelStoreSettings.from_env())
    )
    print("Placeholder model published successfully.")
