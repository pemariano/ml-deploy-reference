#!/usr/bin/env bash
#
# config.sh — shared settings for every deploy step.
#
# This file is SOURCED by the other scripts
# Every value below is a default: a variable already set in the environment wins, 
# which is how the CD workflow (and you) override it:
#   AWS_REGION=sa-east-1 ./scripts/deploy.sh

# -e: exit as soon as a command fails
# -u: treat unset variables as errors
# -o pipefail: a pipeline fails if ANY command in it fails (not only the last one)
# shellcheck disable=SC2034
set -euo pipefail

# Absolute paths of this folder, of the scripts folder and of the project root.
# Resolving paths this way lets you run the scripts from any directory.
COMMON_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS_DIR="$(cd "${COMMON_DIR}/.." && pwd)"
PROJECT_ROOT="$(cd "${SCRIPTS_DIR}/.." && pwd)"

# ---- Settings you may want to change ---------------------------------------
AWS_REGION="${AWS_REGION:-us-east-1}"                                   # region where everything is created
LAMBDA_FUNCTION_NAME="${LAMBDA_FUNCTION_NAME:-mlops-model}"             # Lambda function name
ECR_REPOSITORY_NAME="${ECR_REPOSITORY_NAME:-mlops-model}"               # ECR repository name
LAMBDA_ROLE_NAME="${LAMBDA_ROLE_NAME:-mlops-model-lambda-role}"         # IAM execution role of the Lambda
LAMBDA_MEMORY_MB="${LAMBDA_MEMORY_MB:-1024}"                            # Lambda memory (CPU scales with it)
LAMBDA_TIMEOUT_S="${LAMBDA_TIMEOUT_S:-30}"                              # max seconds per invocation
LAMBDA_ARCHITECTURE="${LAMBDA_ARCHITECTURE:-arm64}"                     # arm64 | x86_64 (image and function must match)
FUNCTION_URL_AUTH_TYPE="${FUNCTION_URL_AUTH_TYPE:-NONE}"                # function URL: AWS_IAM (private) | NONE (public)
MLFLOW_RESOURCE_PREFIX="${MLFLOW_RESOURCE_PREFIX:-${LAMBDA_FUNCTION_NAME}-mlflow}" # prefix of every MLflow resource name
MLFLOW_PORT="${MLFLOW_PORT:-5000}"                                      # port of the MLflow server (UI and API)
MLFLOW_EC2_INSTANCE_TYPE="${MLFLOW_EC2_INSTANCE_TYPE:-t4g.small}"       # EC2 type; must be arm64 (Graviton)
MLFLOW_DB_INSTANCE_CLASS="${MLFLOW_DB_INSTANCE_CLASS:-db.t4g.micro}"    # RDS instance class of the MLflow database
TRAIN_RUNS="${TRAIN_RUNS:-3}"                                           # candidate models trained on each deploy

# ---- Settings you rarely change --------------------------------------------------
MODELS_PREFIX="${MODELS_PREFIX:-models}"                                # bucket folder of the champion model (read by Python too)
MLFLOW_ARTIFACTS_PREFIX="${MLFLOW_ARTIFACTS_PREFIX:-mlflow-artifacts}"  # bucket folder of the MLflow artifacts
MLFLOW_DB_ENGINE="${MLFLOW_DB_ENGINE:-postgres}"                        # RDS engine of the MLflow database
MLFLOW_DB_STORAGE_GB="${MLFLOW_DB_STORAGE_GB:-20}"                      # RDS disk size
MLFLOW_DB_NAME="${MLFLOW_DB_NAME:-mlflow}"                              # database name
MLFLOW_DB_USER="${MLFLOW_DB_USER:-mlflow}"                              # database user
MLFLOW_DB_PORT="${MLFLOW_DB_PORT:-5432}"                                # database port (PostgreSQL)
MLFLOW_SERVER_AMI_PARAM="${MLFLOW_SERVER_AMI_PARAM:-/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64}" # SSM parameter with the latest AMI
LAMBDA_S3_POLICY_NAME="${LAMBDA_S3_POLICY_NAME:-champion-model-read}"   # inline policy of the Lambda role
MLFLOW_SERVER_POLICY_NAME="${MLFLOW_SERVER_POLICY_NAME:-mlflow-server}" # inline policy of the MLflow server role

# Translate the Lambda architecture name into the Docker platform name.
case "$LAMBDA_ARCHITECTURE" in
  arm64)  DOCKER_PLATFORM="linux/arm64" ;;
  x86_64) DOCKER_PLATFORM="linux/amd64" ;;
  *) echo "LAMBDA_ARCHITECTURE must be 'arm64' or 'x86_64' (got '$LAMBDA_ARCHITECTURE')" >&2; exit 1 ;;
esac

# Make the AWS CLI use the chosen region for every command.
export AWS_DEFAULT_REGION="$AWS_REGION"

# ---- Values derived from your AWS account ----------------------------------

# Account ID of the credentials currently configured in the AWS CLI.
AWS_ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"

# Address of your private container registry (ECR).
ECR_REGISTRY="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

# Image tag = short git commit hash, so each image can be traced back to a commit.
IMAGE_TAG="${IMAGE_TAG:-$(git -C "$PROJECT_ROOT" rev-parse --short HEAD)}"

# Full image address and the role ARN, reused by several steps.
IMAGE_URI="${ECR_REGISTRY}/${ECR_REPOSITORY_NAME}:${IMAGE_TAG}"
LAMBDA_ROLE_ARN="arn:aws:iam::${AWS_ACCOUNT_ID}:role/${LAMBDA_ROLE_NAME}"

# ---- Names of the model lifecycle resources (MLflow, S3, RDS) ---------------

# Bucket names are global, so the account and region are part of the name.
S3_BUCKET_NAME="${S3_BUCKET_NAME:-${ECR_REPOSITORY_NAME}-models-${AWS_ACCOUNT_ID}-${AWS_REGION}}"

# Environment variables of the Lambda function.
LAMBDA_ENVIRONMENT_VARIABLES="MODEL_STORE_URI=s3://${S3_BUCKET_NAME},MODELS_PREFIX=${MODELS_PREFIX}" # makes it load the champion from S3
MLFLOW_SERVER_SECURITY_GROUP_NAME="${MLFLOW_RESOURCE_PREFIX}-server-sg"           # firewall of the MLflow server
MLFLOW_DB_SECURITY_GROUP_NAME="${MLFLOW_RESOURCE_PREFIX}-db-sg"                   # firewall of the database
MLFLOW_DB_INSTANCE_ID="${MLFLOW_RESOURCE_PREFIX}-db"                              # RDS instance identifier
MLFLOW_DB_SUBNET_GROUP_NAME="${MLFLOW_RESOURCE_PREFIX}-db-subnet-group"           # subnets RDS may place the database in
MLFLOW_DB_PASSWORD_PARAM="/${MLFLOW_RESOURCE_PREFIX}/db-password"                 # SSM parameter that holds the DB password
MLFLOW_SERVER_ROLE_NAME="${MLFLOW_RESOURCE_PREFIX}-server-role"                   # IAM role of the MLflow server
MLFLOW_SERVER_INSTANCE_PROFILE_NAME="${MLFLOW_RESOURCE_PREFIX}-server-profile"    # instance profile that carries that role

# ---- Helpers shared by the MLflow steps -------------------------------------

# Every account has a default VPC with public subnets in each availability zone.
# Using it keeps the network simple: no VPC, route table or gateway to create.
default_vpc_id() {
  aws ec2 describe-vpcs --filters Name=isDefault,Values=true \
    --query 'Vpcs[0].VpcId' --output text
}

# Prints the ID of the security group with the given name (in the default VPC),
# or nothing when it does not exist.
security_group_id() {
  local group_id
  group_id="$(aws ec2 describe-security-groups \
    --filters "Name=group-name,Values=$1" "Name=vpc-id,Values=$(default_vpc_id)" \
    --query 'SecurityGroups[0].GroupId' --output text)"
  [ "$group_id" = "None" ] || echo "$group_id"
}

# Prints the ID of the MLflow server instance (if it exists and is not terminated).
mlflow_instance_id() {
  local instance_id
  instance_id="$(aws ec2 describe-instances \
    --filters "Name=tag:Name,Values=${MLFLOW_RESOURCE_PREFIX}" \
              "Name=instance-state-name,Values=pending,running,stopping,stopped" \
    --query 'Reservations[0].Instances[0].InstanceId' --output text)"
  [ "$instance_id" = "None" ] || echo "$instance_id"
}

# Prints the public IP of the given instance.
instance_public_ip() {
  aws ec2 describe-instances --instance-ids "$1" \
    --query 'Reservations[0].Instances[0].PublicIpAddress' --output text
}
