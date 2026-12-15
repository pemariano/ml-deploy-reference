#!/usr/bin/env bash
#
# 02_s3.sh — Amazon S3: create the bucket that holds the models and MLflow artifacts.
#
# Layout of the bucket:
#   <MODELS_PREFIX>/vN/model.joblib   one immutable file per model version
#   <MODELS_PREFIX>/champion.json     pointer to the version that serving must load
#   <MLFLOW_ARTIFACTS_PREFIX>/...     artifacts stored by the MLflow server

source "$(dirname "${BASH_SOURCE[0]}")/../common/config.sh"

echo "==> [S3] Ensuring bucket exists: ${S3_BUCKET_NAME}"

# `head-bucket` succeeds only if the bucket exists and belongs to you.
if aws s3api head-bucket --bucket "$S3_BUCKET_NAME" >/dev/null 2>&1; then
  echo "    Bucket already exists, skipping."
elif [ "$AWS_REGION" = "us-east-1" ]; then
  # us-east-1 is the default location and does not accept a LocationConstraint.
  aws s3api create-bucket --bucket "$S3_BUCKET_NAME" >/dev/null
else
  aws s3api create-bucket \
    --bucket "$S3_BUCKET_NAME" \
    --create-bucket-configuration LocationConstraint="$AWS_REGION" >/dev/null
fi

# The bucket must never be public. Safe to re-run: it just sets the same flags again.
aws s3api put-public-access-block \
  --bucket "$S3_BUCKET_NAME" \
  --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

echo "==> [S3] Done: s3://${S3_BUCKET_NAME}"
