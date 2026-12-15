#!/usr/bin/env bash
#
# 05_train.sh — train candidate models, pick the champion and publish it to S3.
#
# It runs the project CLI against the MLflow server created by 04_ec2_mlflow.sh:
#   1. `cli.py run-experiments` trains TRAIN_RUNS models with random hyperparameters and
#      logs each run (params, metrics, model) to MLflow.
#   2. `cli.py promote` gives the best run the "champion" alias and publishes its model
#      to the S3 bucket (the model file plus champion.json), where the Lambda reads it.

source "$(dirname "${BASH_SOURCE[0]}")/../common/config.sh"

command -v uv >/dev/null 2>&1 || { echo "uv is required to run the training. See https://docs.astral.sh/uv/" >&2; exit 1; }

MLFLOW_INSTANCE_ID="$(mlflow_instance_id)"
if [ -z "$MLFLOW_INSTANCE_ID" ]; then
  echo "MLflow server not found. Run ./scripts/steps/04_ec2_mlflow.sh first." >&2
  exit 1
fi

# These variables are read by the Python code (see src/config.py):
#   MLFLOW_TRACKING_URI : where the MLflow server is.
#   MODEL_STORE_URI     : where `promote` publishes the champion (the Lambda reads from here).
#   MODELS_PREFIX       : folder of the champion in the bucket (kept in sync with the IAM policy).
MLFLOW_TRACKING_URI="http://$(instance_public_ip "$MLFLOW_INSTANCE_ID"):${MLFLOW_PORT}"
export MLFLOW_TRACKING_URI
export MODEL_STORE_URI="s3://${S3_BUCKET_NAME}"
export MODELS_PREFIX

echo "==> [Train] Training ${TRAIN_RUNS} candidate models (tracking: ${MLFLOW_TRACKING_URI})"
cd "$PROJECT_ROOT"
uv run python cli.py run-experiments --runs "$TRAIN_RUNS"

echo "==> [Train] Promoting the best run to champion"
uv run python cli.py promote

echo "==> [Train] Done: champion published to s3://${S3_BUCKET_NAME}/${MODELS_PREFIX}/champion.json"
