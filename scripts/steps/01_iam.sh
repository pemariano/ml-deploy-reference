#!/usr/bin/env bash
#
# 01_iam.sh — IAM: create the roles that the Lambda function and the MLflow server run as.
#
#   - Lambda execution role: write logs to CloudWatch and read the champion model from S3
#   - MLflow server role (EC2): read and write MLflow artifacts in S3 and read the
#     database password from SSM Parameter Store
#
# Policies only mention names, so the bucket and the parameter need not exist yet.
# Safe to re-run: roles are created once, inline policies are rewritten every time.

source "$(dirname "${BASH_SOURCE[0]}")/../common/config.sh"

IAM_CHANGED=0

# ---- Lambda execution role -----------------------------------------------------
echo "==> [IAM] Ensuring role exists: ${LAMBDA_ROLE_NAME}"

# get-role fails when the role is missing, so this block runs on the first deploy only.
if ! aws iam get-role --role-name "$LAMBDA_ROLE_NAME" >/dev/null 2>&1; then

  # Trust policy: WHO may assume the role (only the Lambda service).
  aws iam create-role \
    --role-name "$LAMBDA_ROLE_NAME" \
    --assume-role-policy-document '{
      "Version": "2012-10-17",
      "Statement": [{
        "Effect": "Allow",
        "Principal": {"Service": "lambda.amazonaws.com"},
        "Action": "sts:AssumeRole"
      }]
    }' >/dev/null

  # Permissions: AWS-managed policy that only allows writing logs to CloudWatch.
  aws iam attach-role-policy \
    --role-name "$LAMBDA_ROLE_NAME" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole

  IAM_CHANGED=1
else
  echo "    Role already exists, skipping."
fi

echo "==> [IAM] Ensuring the function can read the champion model from S3"
# Outside the if on purpose: put-role-policy replaces the policy, so a re-run applies changes.
# Read-only, models prefix only. ListBucket makes S3 answer "not found" (not "denied")
# for a missing champion.json.
aws iam put-role-policy \
  --role-name "$LAMBDA_ROLE_NAME" \
  --policy-name "$LAMBDA_S3_POLICY_NAME" \
  --policy-document "{
    \"Version\": \"2012-10-17\",
    \"Statement\": [
      {
        \"Effect\": \"Allow\",
        \"Action\": \"s3:GetObject\",
        \"Resource\": \"arn:aws:s3:::${S3_BUCKET_NAME}/${MODELS_PREFIX}/*\"
      },
      {
        \"Effect\": \"Allow\",
        \"Action\": \"s3:ListBucket\",
        \"Resource\": \"arn:aws:s3:::${S3_BUCKET_NAME}\",
        \"Condition\": {\"StringLike\": {\"s3:prefix\": \"${MODELS_PREFIX}/*\"}}
      }
    ]
  }"

# ---- MLflow server role (EC2) ----------------------------------------------------
echo "==> [IAM] Ensuring the MLflow server role exists: ${MLFLOW_SERVER_ROLE_NAME}"

if ! aws iam get-role --role-name "$MLFLOW_SERVER_ROLE_NAME" >/dev/null 2>&1; then
  # Trust policy: only the EC2 service may assume this role.
  aws iam create-role \
    --role-name "$MLFLOW_SERVER_ROLE_NAME" \
    --assume-role-policy-document '{
      "Version": "2012-10-17",
      "Statement": [{
        "Effect": "Allow",
        "Principal": {"Service": "ec2.amazonaws.com"},
        "Action": "sts:AssumeRole"
      }]
    }' >/dev/null
  IAM_CHANGED=1
else
  echo "    Role already exists, skipping."
fi

# The server writes MLflow artifacts to S3 (not under models/) and reads the DB password from SSM.
aws iam put-role-policy \
  --role-name "$MLFLOW_SERVER_ROLE_NAME" \
  --policy-name "$MLFLOW_SERVER_POLICY_NAME" \
  --policy-document "{
    \"Version\": \"2012-10-17\",
    \"Statement\": [
      {
        \"Effect\": \"Allow\",
        \"Action\": [\"s3:GetObject\", \"s3:PutObject\", \"s3:DeleteObject\",
                    \"s3:AbortMultipartUpload\", \"s3:ListMultipartUploadParts\"],
        \"Resource\": \"arn:aws:s3:::${S3_BUCKET_NAME}/${MLFLOW_ARTIFACTS_PREFIX}/*\"
      },
      {
        \"Effect\": \"Allow\",
        \"Action\": [\"s3:ListBucket\", \"s3:GetBucketLocation\"],
        \"Resource\": \"arn:aws:s3:::${S3_BUCKET_NAME}\"
      },
      {
        \"Effect\": \"Allow\",
        \"Action\": \"ssm:GetParameter\",
        \"Resource\": \"arn:aws:ssm:${AWS_REGION}:${AWS_ACCOUNT_ID}:parameter${MLFLOW_DB_PASSWORD_PARAM}\"
      }
    ]
  }"

# Instance profile: the wrapper that attaches a role to an EC2 instance.
if ! aws iam get-instance-profile --instance-profile-name "$MLFLOW_SERVER_INSTANCE_PROFILE_NAME" >/dev/null 2>&1; then
  aws iam create-instance-profile --instance-profile-name "$MLFLOW_SERVER_INSTANCE_PROFILE_NAME" >/dev/null
  aws iam add-role-to-instance-profile \
    --instance-profile-name "$MLFLOW_SERVER_INSTANCE_PROFILE_NAME" \
    --role-name "$MLFLOW_SERVER_ROLE_NAME"
  IAM_CHANGED=1
fi

if [ "$IAM_CHANGED" = "1" ]; then
  # New roles take seconds to propagate; without this, create-function/run-instances may fail.
  echo "    Waiting for IAM propagation..."
  sleep 10
fi

echo "==> [IAM] Done: ${LAMBDA_ROLE_ARN} and ${MLFLOW_SERVER_ROLE_NAME}"
