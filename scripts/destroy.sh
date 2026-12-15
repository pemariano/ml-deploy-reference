#!/usr/bin/env bash
#
# destroy.sh — deletes everything created by deploy.sh, to avoid leftover costs.
#
# Usage:
#   ./scripts/destroy.sh            # asks for confirmation first
#   YES=1 ./scripts/destroy.sh      # skips the confirmation (e.g. in automation)
# Every step checks that the resource exists first, so it is safe to run more than once.

source "$(dirname "${BASH_SOURCE[0]}")/common/config.sh"

# ---- Confirmation -----------------------------------------------------------
# Deleting is irreversible, so require typing the function name unless YES=1 is set.
if [ "${YES:-}" != "1" ]; then
  echo "This will permanently delete, in account ${AWS_ACCOUNT_ID} (${AWS_REGION}):"
  echo "  - Lambda function and function URL: ${LAMBDA_FUNCTION_NAME}"
  echo "  - CloudWatch log group:             /aws/lambda/${LAMBDA_FUNCTION_NAME}"
  echo "  - ECR repository and ALL images:    ${ECR_REPOSITORY_NAME}"
  echo "  - IAM role:                         ${LAMBDA_ROLE_NAME}"
  echo "  - MLflow server (EC2) and its role: ${MLFLOW_RESOURCE_PREFIX}"
  echo "  - MLflow database (RDS):            ${MLFLOW_DB_INSTANCE_ID}"
  echo "  - Security groups:                  ${MLFLOW_SERVER_SECURITY_GROUP_NAME}, ${MLFLOW_DB_SECURITY_GROUP_NAME}"
  echo "  - SSM parameter (DB password):      ${MLFLOW_DB_PASSWORD_PARAM}"
  echo "  - S3 bucket and ALL models:         ${S3_BUCKET_NAME}"
  read -r -p "Type the function name to confirm: " ANSWER
  [ "$ANSWER" = "$LAMBDA_FUNCTION_NAME" ] || { echo "Aborted."; exit 1; }
fi

# ---- 1. Function URL --------------------------------------------------------
echo "==> [URL] Deleting function URL"
# `get-function-url-config` succeeds only if a URL exists.
if aws lambda get-function-url-config --function-name "$LAMBDA_FUNCTION_NAME" >/dev/null 2>&1; then
  aws lambda delete-function-url-config --function-name "$LAMBDA_FUNCTION_NAME"
else
  echo "    Not found, skipping."
fi

# ---- 2. Lambda function -----------------------------------------------------
echo "==> [Lambda] Deleting function: ${LAMBDA_FUNCTION_NAME}"
# Deleting the function also removes its resource-based policy (the public-access permissions).
if aws lambda get-function --function-name "$LAMBDA_FUNCTION_NAME" >/dev/null 2>&1; then
  aws lambda delete-function --function-name "$LAMBDA_FUNCTION_NAME"
else
  echo "    Not found, skipping."
fi

# ---- 3. CloudWatch logs -----------------------------------------------------
echo "==> [Logs] Deleting log group: /aws/lambda/${LAMBDA_FUNCTION_NAME}"
# Lambda creates this log group automatically on the first invocation and does NOT
# delete it with the function, so logs would keep being stored (and billed).
# The prefix also matches longer names (mlops-model-test), so the query keeps only the exact name.
if [ -n "$(aws logs describe-log-groups \
      --log-group-name-prefix "/aws/lambda/${LAMBDA_FUNCTION_NAME}" \
      --query "logGroups[?logGroupName=='/aws/lambda/${LAMBDA_FUNCTION_NAME}'].logGroupName" --output text)" ]; then
  aws logs delete-log-group --log-group-name "/aws/lambda/${LAMBDA_FUNCTION_NAME}"
else
  echo "    Not found, skipping."
fi

# ---- 4. ECR repository ------------------------------------------------------
echo "==> [ECR] Deleting repository: ${ECR_REPOSITORY_NAME}"
# --force deletes the repository even though it still contains images.
if aws ecr describe-repositories --repository-names "$ECR_REPOSITORY_NAME" >/dev/null 2>&1; then
  aws ecr delete-repository --repository-name "$ECR_REPOSITORY_NAME" --force >/dev/null
else
  echo "    Not found, skipping."
fi

# ---- 5. IAM role ------------------------------------------------------------
echo "==> [IAM] Deleting role: ${LAMBDA_ROLE_NAME}"
if aws iam get-role --role-name "$LAMBDA_ROLE_NAME" >/dev/null 2>&1; then
  # A role can only be deleted after every policy is detached from it.
  # list-attached-role-policies returns the ARNs of all attached managed policies.
  for POLICY_ARN in $(aws iam list-attached-role-policies \
      --role-name "$LAMBDA_ROLE_NAME" \
      --query 'AttachedPolicies[].PolicyArn' --output text); do
    aws iam detach-role-policy --role-name "$LAMBDA_ROLE_NAME" --policy-arn "$POLICY_ARN"
  done
  # Inline policies (like the S3 read policy) must be deleted too.
  for POLICY_NAME in $(aws iam list-role-policies \
      --role-name "$LAMBDA_ROLE_NAME" \
      --query 'PolicyNames[]' --output text); do
    aws iam delete-role-policy --role-name "$LAMBDA_ROLE_NAME" --policy-name "$POLICY_NAME"
  done
  aws iam delete-role --role-name "$LAMBDA_ROLE_NAME"
else
  echo "    Not found, skipping."
fi

# ---- 6. MLflow server (EC2) -------------------------------------------------
echo "==> [EC2] Terminating the MLflow server"
MLFLOW_INSTANCE_ID="$(mlflow_instance_id)"
if [ -n "$MLFLOW_INSTANCE_ID" ]; then
  aws ec2 terminate-instances --instance-ids "$MLFLOW_INSTANCE_ID" >/dev/null
  # The security groups can only be deleted after the instance is gone.
  aws ec2 wait instance-terminated --instance-ids "$MLFLOW_INSTANCE_ID"
else
  echo "    Not found, skipping."
fi

echo "==> [IAM] Deleting the MLflow server role: ${MLFLOW_SERVER_ROLE_NAME}"
# The role sits inside an instance profile, which must be emptied and deleted first.
if aws iam get-instance-profile --instance-profile-name "$MLFLOW_SERVER_INSTANCE_PROFILE_NAME" >/dev/null 2>&1; then
  aws iam remove-role-from-instance-profile \
    --instance-profile-name "$MLFLOW_SERVER_INSTANCE_PROFILE_NAME" --role-name "$MLFLOW_SERVER_ROLE_NAME" || true
  aws iam delete-instance-profile --instance-profile-name "$MLFLOW_SERVER_INSTANCE_PROFILE_NAME"
fi
if aws iam get-role --role-name "$MLFLOW_SERVER_ROLE_NAME" >/dev/null 2>&1; then
  for POLICY_NAME in $(aws iam list-role-policies \
      --role-name "$MLFLOW_SERVER_ROLE_NAME" \
      --query 'PolicyNames[]' --output text); do
    aws iam delete-role-policy --role-name "$MLFLOW_SERVER_ROLE_NAME" --policy-name "$POLICY_NAME"
  done
  aws iam delete-role --role-name "$MLFLOW_SERVER_ROLE_NAME"
else
  echo "    Not found, skipping."
fi

# ---- 7. MLflow database (RDS) -----------------------------------------------
echo "==> [RDS] Deleting database: ${MLFLOW_DB_INSTANCE_ID}"
if aws rds describe-db-instances --db-instance-identifier "$MLFLOW_DB_INSTANCE_ID" >/dev/null 2>&1; then
  # No final snapshot and no kept backups: the data is disposable and a snapshot is billed.
  aws rds delete-db-instance \
    --db-instance-identifier "$MLFLOW_DB_INSTANCE_ID" \
    --skip-final-snapshot \
    --delete-automated-backups >/dev/null
  aws rds wait db-instance-deleted --db-instance-identifier "$MLFLOW_DB_INSTANCE_ID"
else
  echo "    Not found, skipping."
fi

echo "==> [RDS] Deleting subnet group: ${MLFLOW_DB_SUBNET_GROUP_NAME}"
if aws rds describe-db-subnet-groups --db-subnet-group-name "$MLFLOW_DB_SUBNET_GROUP_NAME" >/dev/null 2>&1; then
  aws rds delete-db-subnet-group --db-subnet-group-name "$MLFLOW_DB_SUBNET_GROUP_NAME"
else
  echo "    Not found, skipping."
fi

# ---- 8. Security groups -----------------------------------------------------
# The database group goes first: it has a rule that references the MLflow server group.
for SECURITY_GROUP_NAME in "$MLFLOW_DB_SECURITY_GROUP_NAME" "$MLFLOW_SERVER_SECURITY_GROUP_NAME"; do
  echo "==> [EC2] Deleting security group: ${SECURITY_GROUP_NAME}"
  SECURITY_GROUP_ID="$(security_group_id "$SECURITY_GROUP_NAME")"
  if [ -n "$SECURITY_GROUP_ID" ]; then
    aws ec2 delete-security-group --group-id "$SECURITY_GROUP_ID"
  else
    echo "    Not found, skipping."
  fi
done

# ---- 9. SSM parameter -------------------------------------------------------
echo "==> [SSM] Deleting parameter: ${MLFLOW_DB_PASSWORD_PARAM}"
if aws ssm get-parameter --name "$MLFLOW_DB_PASSWORD_PARAM" >/dev/null 2>&1; then
  aws ssm delete-parameter --name "$MLFLOW_DB_PASSWORD_PARAM"
else
  echo "    Not found, skipping."
fi

# ---- 10. S3 bucket ----------------------------------------------------------
echo "==> [S3] Deleting bucket: ${S3_BUCKET_NAME}"
if aws s3api head-bucket --bucket "$S3_BUCKET_NAME" >/dev/null 2>&1; then
  # A bucket must be empty before it can be deleted. Versioning is off, so this is enough.
  aws s3 rm "s3://${S3_BUCKET_NAME}" --recursive >/dev/null
  aws s3api delete-bucket --bucket "$S3_BUCKET_NAME"
else
  echo "    Not found, skipping."
fi

echo
echo "Everything was deleted."
