#!/usr/bin/env bash
#
# 04_ec2_mlflow.sh — EC2: run the MLflow tracking server (UI, API and model registry).
#
# What it creates:
#   - a security group that opens the MLflow port to every IP (the UI is public)
#   - a rule that lets the server (and only it) talk to the database
#   - one small EC2 instance that installs and starts MLflow when it boots
#     (see common/mlflow_server_first_boot.sh.tpl)

source "$(dirname "${BASH_SOURCE[0]}")/../common/config.sh"

VPC_ID="$(default_vpc_id)"

# The instance needs the role created by 01_iam.sh.
if ! aws iam get-instance-profile --instance-profile-name "$MLFLOW_SERVER_INSTANCE_PROFILE_NAME" >/dev/null 2>&1; then
  echo "Instance profile ${MLFLOW_SERVER_INSTANCE_PROFILE_NAME} not found. Run ./scripts/steps/01_iam.sh first." >&2
  exit 1
fi

# ---- Security groups ------------------------------------------------------------
echo "==> [EC2] Ensuring security group exists: ${MLFLOW_SERVER_SECURITY_GROUP_NAME}"
if [ -z "$(security_group_id "$MLFLOW_SERVER_SECURITY_GROUP_NAME")" ]; then
  aws ec2 create-security-group \
    --group-name "$MLFLOW_SERVER_SECURITY_GROUP_NAME" \
    --description "MLflow server" \
    --vpc-id "$VPC_ID" >/dev/null
fi
MLFLOW_SERVER_SECURITY_GROUP_ID="$(security_group_id "$MLFLOW_SERVER_SECURITY_GROUP_NAME")"
MLFLOW_DB_SECURITY_GROUP_ID="$(security_group_id "$MLFLOW_DB_SECURITY_GROUP_NAME")"

# ---- Access ---------------------------------------------------------------------
echo "==> [EC2] Allowing the MLflow server to reach the database (port ${MLFLOW_DB_PORT})"
# The database accepts connections only from members of the MLflow server's security group.
MLFLOW_DB_ALLOWED_SECURITY_GROUPS="$(aws ec2 describe-security-groups --group-ids "$MLFLOW_DB_SECURITY_GROUP_ID" \
  --query 'SecurityGroups[0].IpPermissions[].UserIdGroupPairs[].GroupId' --output text)"
if [[ "$MLFLOW_DB_ALLOWED_SECURITY_GROUPS" != *"$MLFLOW_SERVER_SECURITY_GROUP_ID"* ]]; then
  aws ec2 authorize-security-group-ingress \
    --group-id "$MLFLOW_DB_SECURITY_GROUP_ID" \
    --protocol tcp \
    --port "$MLFLOW_DB_PORT" \
    --source-group "$MLFLOW_SERVER_SECURITY_GROUP_ID" >/dev/null
fi

echo "==> [EC2] Opening the MLflow port (${MLFLOW_PORT}) to every IP"
# The UI is meant to be opened from anywhere while the stack is up. MLflow has no login, so
# anyone who finds the address can read and write runs until destroy.sh runs!
MLFLOW_SERVER_OPEN_CIDRS="$(aws ec2 describe-security-groups --group-ids "$MLFLOW_SERVER_SECURITY_GROUP_ID" \
  --query 'SecurityGroups[0].IpPermissions[].IpRanges[].CidrIp' --output text)"
if [[ "$MLFLOW_SERVER_OPEN_CIDRS" != *"0.0.0.0/0"* ]]; then
  aws ec2 authorize-security-group-ingress \
    --group-id "$MLFLOW_SERVER_SECURITY_GROUP_ID" \
    --protocol tcp \
    --port "$MLFLOW_PORT" \
    --cidr 0.0.0.0/0 >/dev/null
fi

# ---- The server instance --------------------------------------------------------
echo "==> [EC2] Ensuring MLflow server exists: ${MLFLOW_RESOURCE_PREFIX}"
MLFLOW_INSTANCE_ID="$(mlflow_instance_id)"

if [ -n "$MLFLOW_INSTANCE_ID" ]; then
  echo "    Instance already exists: ${MLFLOW_INSTANCE_ID}"
else
  # Latest Amazon Linux 2023 image for arm64 (Graviton), published by AWS as an SSM parameter.
  MLFLOW_AMI_ID="$(aws ssm get-parameter \
    --name "$MLFLOW_SERVER_AMI_PARAM" \
    --query Parameter.Value --output text)"
  MLFLOW_SUBNET_ID="$(aws ec2 describe-subnets \
    --filters "Name=vpc-id,Values=${VPC_ID}" "Name=default-for-az,Values=true" \
    --query 'Subnets[0].SubnetId' --output text)"
  MLFLOW_DB_HOST="$(aws rds describe-db-instances \
    --db-instance-identifier "$MLFLOW_DB_INSTANCE_ID" \
    --query 'DBInstances[0].Endpoint.Address' --output text)"

  # MLflow version locked in uv.lock (the line after `name = "mlflow"`), installed on the server too.
  MLFLOW_VERSION="$(awk '/^name = "mlflow"$/ { getline; gsub(/version = |"/, ""); print }' "${PROJECT_ROOT}/uv.lock")"
  [ -n "$MLFLOW_VERSION" ] || { echo "mlflow not found in uv.lock." >&2; exit 1; }

  # Fill the placeholders (__LIKE_THIS__) of the boot script with this deploy's values.
  # sed uses | as the separator because some values contain slashes.
  USER_DATA_FILE="$(mktemp)"
  sed \
    -e "s|__AWS_REGION__|${AWS_REGION}|g" \
    -e "s|__MLFLOW_DB_HOST__|${MLFLOW_DB_HOST}|g" \
    -e "s|__MLFLOW_DB_PASSWORD_PARAM__|${MLFLOW_DB_PASSWORD_PARAM}|g" \
    -e "s|__S3_BUCKET_NAME__|${S3_BUCKET_NAME}|g" \
    -e "s|__MLFLOW_PORT__|${MLFLOW_PORT}|g" \
    -e "s|__MLFLOW_VERSION__|${MLFLOW_VERSION}|g" \
    -e "s|__MLFLOW_ARTIFACTS_PREFIX__|${MLFLOW_ARTIFACTS_PREFIX}|g" \
    -e "s|__MLFLOW_DB_USER__|${MLFLOW_DB_USER}|g" \
    -e "s|__MLFLOW_DB_NAME__|${MLFLOW_DB_NAME}|g" \
    -e "s|__MLFLOW_DB_PORT__|${MLFLOW_DB_PORT}|g" \
    "${COMMON_DIR}/mlflow_server_first_boot.sh.tpl" > "$USER_DATA_FILE"

  # --metadata-options  : require IMDSv2 (session tokens) for the instance metadata service.
  # --user-data         : script that installs and starts MLflow on first boot.
  # The default VPC subnets assign a public IP automatically.
  MLFLOW_INSTANCE_ID="$(aws ec2 run-instances \
    --image-id "$MLFLOW_AMI_ID" \
    --instance-type "$MLFLOW_EC2_INSTANCE_TYPE" \
    --subnet-id "$MLFLOW_SUBNET_ID" \
    --security-group-ids "$MLFLOW_SERVER_SECURITY_GROUP_ID" \
    --iam-instance-profile Name="$MLFLOW_SERVER_INSTANCE_PROFILE_NAME" \
    --metadata-options HttpTokens=required,HttpPutResponseHopLimit=2 \
    --user-data "file://${USER_DATA_FILE}" \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=${MLFLOW_RESOURCE_PREFIX}}]" \
    --query 'Instances[0].InstanceId' --output text)"
  rm -f "$USER_DATA_FILE"
fi

# ---- Wait until MLflow is ready --------------------------------------------------
aws ec2 wait instance-running --instance-ids "$MLFLOW_INSTANCE_ID"
MLFLOW_PUBLIC_IP="$(instance_public_ip "$MLFLOW_INSTANCE_ID")"

echo "==> [EC2] Waiting for MLflow to answer at http://${MLFLOW_PUBLIC_IP}:${MLFLOW_PORT} (the first boot takes a few minutes)"
MLFLOW_HEALTHY=0
for _ in $(seq 1 90); do
  if curl -fsS --max-time 5 "http://${MLFLOW_PUBLIC_IP}:${MLFLOW_PORT}/health" >/dev/null 2>&1; then
    MLFLOW_HEALTHY=1
    break
  fi
  sleep 10
done

if [ "$MLFLOW_HEALTHY" != "1" ]; then
  echo "MLflow did not become healthy in time. To see what happened on the instance:" >&2
  echo "  aws ec2 get-console-output --instance-id ${MLFLOW_INSTANCE_ID} --latest --output text" >&2
  exit 1
fi

echo "==> [EC2] Done: http://${MLFLOW_PUBLIC_IP}:${MLFLOW_PORT}"
