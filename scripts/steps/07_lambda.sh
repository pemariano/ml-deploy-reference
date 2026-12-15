#!/usr/bin/env bash
#
# 07_lambda.sh — Lambda: create the function from the ECR image, or update it.

source "$(dirname "${BASH_SOURCE[0]}")/../common/config.sh"

echo "==> [Lambda] Creating or updating function: ${LAMBDA_FUNCTION_NAME}"

if aws lambda get-function --function-name "$LAMBDA_FUNCTION_NAME" >/dev/null 2>&1; then
  # Function exists: point it at the new image.
  aws lambda update-function-code \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --image-uri "$IMAGE_URI" >/dev/null

  # Block until the update has finished and the function is ready to be invoked.
  aws lambda wait function-updated-v2 --function-name "$LAMBDA_FUNCTION_NAME"

  # Make sure the function knows where the champion model is (the S3 bucket). This also
  # covers functions created before the model moved to S3.
  aws lambda update-function-configuration \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --environment "Variables={${LAMBDA_ENVIRONMENT_VARIABLES}}" >/dev/null
  aws lambda wait function-updated-v2 --function-name "$LAMBDA_FUNCTION_NAME"

else
  # First deploy: create the function.
  #   --package-type Image : the code comes from a container image, not a zip file.
  #   --code ImageUri=...  : which ECR image to run (the CMD "app.handler" is in the image).
  #   --role               : the execution role created in 01_iam.sh.
  #   --architectures      : CPU architecture, must match the image platform.
  #   --memory-size        : memory in MB (CPU is allocated proportionally).
  #   --timeout            : maximum run time per invocation, in seconds.
  #   --environment        : MODEL_STORE_URI makes the function load the champion model from S3.
  aws lambda create-function \
    --function-name "$LAMBDA_FUNCTION_NAME" \
    --package-type Image \
    --code ImageUri="$IMAGE_URI" \
    --role "$LAMBDA_ROLE_ARN" \
    --architectures "$LAMBDA_ARCHITECTURE" \
    --memory-size "$LAMBDA_MEMORY_MB" \
    --timeout "$LAMBDA_TIMEOUT_S" \
    --environment "Variables={${LAMBDA_ENVIRONMENT_VARIABLES}}" >/dev/null

  # Block until the function leaves the "Pending" state and becomes "Active".
  aws lambda wait function-active-v2 --function-name "$LAMBDA_FUNCTION_NAME"
fi

echo "==> [Lambda] Done: ${LAMBDA_FUNCTION_NAME}"
