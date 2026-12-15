#!/usr/bin/env bash
#
# 06_ecr.sh — Amazon ECR: create the repository, log in, build and push the image.

source "$(dirname "${BASH_SOURCE[0]}")/../common/config.sh"

echo "==> [ECR] Checking that Docker is running"
docker info >/dev/null 2>&1 || { echo "Docker is not running. Start Docker and try again." >&2; exit 1; }

echo "==> [ECR] Ensuring repository exists: ${ECR_REPOSITORY_NAME}"
aws ecr describe-repositories --repository-names "$ECR_REPOSITORY_NAME" >/dev/null 2>&1 \
  || aws ecr create-repository \
       --repository-name "$ECR_REPOSITORY_NAME" \
       --image-scanning-configuration scanOnPush=true >/dev/null
       # scanOnPush=true: ECR scans every pushed image for known vulnerabilities.

echo "==> [ECR] Logging Docker in to ${ECR_REGISTRY}"
# `get-login-password` prints a temporary (12h) password for ECR.
# It is piped into `docker login`, which reads it from stdin so it never shows up in shell history.
aws ecr get-login-password \
  | docker login --username AWS --password-stdin "$ECR_REGISTRY"

echo "==> [ECR] Building and pushing ${IMAGE_URI} for ${DOCKER_PLATFORM}"
# buildx build: builds the image from the Dockerfile in the project root.
#   --platform     : CPU architecture of the image (must match the Lambda architecture).
#   --provenance=false : don't attach build attestations. By default buildx creates a
#                    multi-manifest image that Lambda rejects with a media type error.
#   --build-arg    : don't bake the placeholder model into the image. In AWS the function
#                    loads the champion model from S3 instead (see 05_train.sh).
#   -t             : name:tag the image will have in ECR.
#   --push         : push straight to the registry after building (no local copy needed).
docker buildx build \
  --platform "$DOCKER_PLATFORM" \
  --provenance=false \
  --build-arg INCLUDE_PLACEHOLDER_MODEL=false \
  -t "$IMAGE_URI" \
  --push \
  "$PROJECT_ROOT"

echo "==> [ECR] Done: ${IMAGE_URI}"
