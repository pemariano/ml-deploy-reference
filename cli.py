"""
cli.py — Command-line interface for the model lifecycle.

Usage:
    python cli.py train
    python cli.py run-experiments --runs 3
    python cli.py promote
    python cli.py predict --features "1.0,2.0,3.0,4.0"

The model store defaults to the ./model_store folder. Use --store (or the
MODEL_STORE_URI variable) for another folder or for a bucket: s3://<bucket>.
"""

import json
from dataclasses import asdict, replace

import click

from src.config import MlflowSettings, ModelStoreSettings
from src.mlops.mlflow_handler import MlflowHandler
from src.mlops.model_promotion import ChampionPromoter
from src.mlops.run_experiments import ExperimentRunner
from src.model.classifier_model import predict as model_predict
from src.model.loader import ModelLoader
from src.model.placeholder import publish_placeholder
from src.storage.factory import build_store

store_option = click.option(
    "--store",
    "store_uri",
    default=None,
    help="Model store: a folder, file:///path or s3://bucket. "
    "Defaults to MODEL_STORE_URI, or ./model_store.",
)


def load_model_store_settings(*, store_uri: str | None) -> ModelStoreSettings:
    """
    Build the model store settings from the environment, optionally overriding the URI.

    Args:
        store_uri: Model store given on the command line, if any.

    Returns:
        The settings.
    """
    model_store_settings = ModelStoreSettings.from_env()
    if store_uri:
        model_store_settings = replace(model_store_settings, model_store_uri=store_uri)
    return model_store_settings


@click.group()
def cli():
    """CLI for managing the ML model lifecycle."""


@cli.command()
@store_option
def train(store_uri: str | None):
    """Train a placeholder model and publish it to the model store."""
    model_store_settings = load_model_store_settings(store_uri=store_uri)
    click.echo("Training model...")
    publish_placeholder(
        model_store=build_store(model_store_settings=model_store_settings)
    )
    click.echo(
        f"Model trained and published to {model_store_settings.model_store_uri}."
    )


@cli.command()
@click.option(
    "--runs",
    default=3,
    show_default=True,
    type=click.IntRange(min=1),
    help="Number of candidate models to train.",
)
@click.option(
    "--seed",
    default=42,
    show_default=True,
    type=int,
    help="Seed for data and params.",
)
def run_experiments(runs: int, seed: int):
    """Train candidate models with random hyperparameters and log them to MLflow."""
    mlflow_handler = MlflowHandler(mlflow_settings=MlflowSettings.from_env())
    click.echo(f"Training {runs} candidate models...")
    run_ids = ExperimentRunner(mlflow_handler=mlflow_handler).run(
        n_runs=runs, seed=seed
    )
    click.echo(f"Logged {len(run_ids)} runs to MLflow.")


@cli.command()
@store_option
def promote(store_uri: str | None):
    """Promote the best MLflow run to champion and publish it to the model store."""
    model_store_settings = load_model_store_settings(store_uri=store_uri)
    promoter = ChampionPromoter(
        mlflow_handler=MlflowHandler(mlflow_settings=MlflowSettings.from_env()),
        model_store=build_store(model_store_settings=model_store_settings),
    )
    pointer = promoter.promote()
    click.echo(json.dumps(asdict(pointer), indent=2))


@cli.command()
@click.option(
    "--features",
    required=True,
    help="Numeric features separated by commas. Example: 1.0,2.0,3.0,4.0",
)
@store_option
def predict(features: str, store_uri: str | None):
    """Make a prediction with the champion model from the model store."""
    try:
        X = [float(f.strip()) for f in features.split(",")]
    except ValueError:
        raise click.BadParameter(
            "All features must be numeric values separated by commas."
        )

    model_store_settings = load_model_store_settings(store_uri=store_uri)
    model_store = build_store(model_store_settings=model_store_settings)
    champion = ModelLoader(model_store=model_store).load_champion()
    result = model_predict(champion=champion, features=X)
    click.echo(json.dumps(result, indent=2))


if __name__ == "__main__":
    cli()
