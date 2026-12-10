#!/usr/bin/env bash
#
# 03_rds.sh — Amazon RDS: PostgreSQL database for the MLflow server.
#
# MLflow keeps runs, params, metrics and the model registry in this database.
# Only the MLflow server (see 04_ec2_mlflow.sh) can reach this database.
# The password is generated once and stored in SSM Parameter Store (SecureString).
# Creating the database takes several minutes.

source "$(dirname "${BASH_SOURCE[0]}")/../common/config.sh"

VPC_ID="$(default_vpc_id)"
if [ "$VPC_ID" = "None" ]; then
  echo "No default VPC in ${AWS_REGION}. Create one with: aws ec2 create-default-vpc" >&2
  exit 1
fi

echo "==> [RDS] Ensuring security group exists: ${MLFLOW_DB_SECURITY_GROUP_NAME}"
# The ingress rule (MLflow server -> database) is added in 04_ec2_mlflow.sh, 
# because it needs the server's security group, which does not exist yet.
if [ -z "$(security_group_id "$MLFLOW_DB_SECURITY_GROUP_NAME")" ]; then
  aws ec2 create-security-group \
    --group-name "$MLFLOW_DB_SECURITY_GROUP_NAME" \
    --description "MLflow database (PostgreSQL)" \
    --vpc-id "$VPC_ID" >/dev/null
fi
MLFLOW_DB_SECURITY_GROUP_ID="$(security_group_id "$MLFLOW_DB_SECURITY_GROUP_NAME")"

echo "==> [RDS] Ensuring subnet group exists: ${MLFLOW_DB_SUBNET_GROUP_NAME}"
# RDS needs subnets in at least two availability zones. The default VPC has one per zone.
if ! aws rds describe-db-subnet-groups --db-subnet-group-name "$MLFLOW_DB_SUBNET_GROUP_NAME" >/dev/null 2>&1; then
  read -r -a MLFLOW_DB_SUBNET_IDS <<< "$(aws ec2 describe-subnets \
    --filters "Name=vpc-id,Values=${VPC_ID}" "Name=default-for-az,Values=true" \
    --query 'Subnets[].SubnetId' --output text)"
  aws rds create-db-subnet-group \
    --db-subnet-group-name "$MLFLOW_DB_SUBNET_GROUP_NAME" \
    --db-subnet-group-description "MLflow database" \
    --subnet-ids "${MLFLOW_DB_SUBNET_IDS[@]}" >/dev/null
fi

echo "==> [RDS] Ensuring the database password exists in SSM: ${MLFLOW_DB_PASSWORD_PARAM}"
if ! aws ssm get-parameter --name "$MLFLOW_DB_PASSWORD_PARAM" >/dev/null 2>&1; then
  # 32 random hex characters: letters and digits only, so it is safe inside a URL.
  aws ssm put-parameter \
    --name "$MLFLOW_DB_PASSWORD_PARAM" \
    --type SecureString \
    --value "$(openssl rand -hex 16)" >/dev/null
fi
MLFLOW_DB_PASSWORD="$(aws ssm get-parameter \
  --name "$MLFLOW_DB_PASSWORD_PARAM" --with-decryption \
  --query Parameter.Value --output text)"

echo "==> [RDS] Ensuring database exists: ${MLFLOW_DB_INSTANCE_ID}"
if aws rds describe-db-instances --db-instance-identifier "$MLFLOW_DB_INSTANCE_ID" >/dev/null 2>&1; then
  echo "    Database already exists, skipping."
else
  # --no-publicly-accessible    : no public IP; only reachable from inside the VPC.
  # --backup-retention-period 0 : no automated backups. The data is disposable (the
  #                               database is deleted by destroy.sh).
  aws rds create-db-instance \
    --db-instance-identifier "$MLFLOW_DB_INSTANCE_ID" \
    --engine "$MLFLOW_DB_ENGINE" \
    --db-instance-class "$MLFLOW_DB_INSTANCE_CLASS" \
    --allocated-storage "$MLFLOW_DB_STORAGE_GB" \
    --db-name "$MLFLOW_DB_NAME" \
    --master-username "$MLFLOW_DB_USER" \
    --master-user-password "$MLFLOW_DB_PASSWORD" \
    --vpc-security-group-ids "$MLFLOW_DB_SECURITY_GROUP_ID" \
    --db-subnet-group-name "$MLFLOW_DB_SUBNET_GROUP_NAME" \
    --no-publicly-accessible \
    --no-multi-az \
    --backup-retention-period 0 \
    --storage-encrypted >/dev/null
fi

echo "    Waiting for the database to become available (this takes several minutes)..."
aws rds wait db-instance-available --db-instance-identifier "$MLFLOW_DB_INSTANCE_ID"

echo "==> [RDS] Done: ${MLFLOW_DB_INSTANCE_ID}"
