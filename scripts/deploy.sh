#!/usr/bin/env bash
#
# deploy.sh — runs every deploy step in order (the number of each step is its position).
#
# Usage:
#   ./scripts/deploy.sh
#   AWS_REGION=sa-east-1 FUNCTION_URL_AUTH_TYPE=AWS_IAM ./scripts/deploy.sh
# Each step can also be run on its own, e.g. ./scripts/steps/06_ecr.sh to only rebuild and push.

source "$(dirname "${BASH_SOURCE[0]}")/common/config.sh"

"${SCRIPTS_DIR}/steps/01_iam.sh"           # roles first: every other service runs as one of them
"${SCRIPTS_DIR}/steps/02_s3.sh"            # bucket for the champion model and the MLflow artifacts
"${SCRIPTS_DIR}/steps/03_rds.sh"           # MLflow database (the server needs its address)
"${SCRIPTS_DIR}/steps/04_ec2_mlflow.sh"    # MLflow server: needs the role, the bucket and the database
"${SCRIPTS_DIR}/steps/05_train.sh"         # candidates and champion: the model must be in S3 before serving
"${SCRIPTS_DIR}/steps/06_ecr.sh"           # build and push the image (no model inside)
"${SCRIPTS_DIR}/steps/07_lambda.sh"        # the function, from the image
"${SCRIPTS_DIR}/steps/08_function_url.sh"  # the HTTPS endpoint, which needs the function

echo
# workflowType=machine_learning opens the "Model training" view; the default GenAI view hides the runs.
echo "Deploy finished. MLflow UI: http://$(instance_public_ip "$(mlflow_instance_id)"):${MLFLOW_PORT}/#/experiments?workflowType=machine_learning"
