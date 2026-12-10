#!/usr/bin/env bash
#
# retrain.sh — train new candidates and swap the champion WITHOUT rebuilding the image.
#
# New runs are compared with ALL previous runs in MLflow.
# After publishing, the Lambda environment is updated: 
# a configuration change makes Lambda discard its warm instances, 
# and the next cold start loads the champion again from S3.
#
# Usage:
#   ./scripts/retrain.sh
#   TRAIN_RUNS=5 ./scripts/retrain.sh

source "$(dirname "${BASH_SOURCE[0]}")/common/config.sh"

"${SCRIPTS_DIR}/steps/05_train.sh"

echo "==> [Lambda] Refreshing warm instances so they load the new champion"
# CHAMPION_REFRESHED_AT is never read by the code. Changing any variable is what matters:
# it forces new execution environments.
aws lambda update-function-configuration \
  --function-name "$LAMBDA_FUNCTION_NAME" \
  --environment "Variables={${LAMBDA_ENVIRONMENT_VARIABLES},CHAMPION_REFRESHED_AT=$(date +%s)}" >/dev/null
aws lambda wait function-updated-v2 --function-name "$LAMBDA_FUNCTION_NAME"

echo "==> [Lambda] Done. The next invocations report the champion version in \"model_version\"."
