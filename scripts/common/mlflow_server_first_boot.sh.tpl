#!/bin/bash
#
# User data of the MLflow server instance. 
# It runs once, as root, when the instance first boots. 
# steps/04_ec2_mlflow.sh fills in the __PLACEHOLDERS__ below.

# Progress is written to /var/log/cloud-init-output.log on the instance.
set -euxo pipefail

dnf install -y python3.11 python3.11-pip
python3.11 -m venv /opt/mlflow
# Same MLflow version as the client in uv.lock, so server and client always match.
/opt/mlflow/bin/pip install --no-cache-dir "mlflow==__MLFLOW_VERSION__" psycopg2-binary boto3

# The database password lives in SSM Parameter Store; the instance role may read it.
# set +x: without it, the trace prints the password to the console output.
set +x
MLFLOW_DB_PASSWORD="$(aws ssm get-parameter \
  --region __AWS_REGION__ \
  --name __MLFLOW_DB_PASSWORD_PARAM__ \
  --with-decryption \
  --query Parameter.Value --output text)"

# Only root can read the file that holds the password.
umask 077
# +psycopg2 names the driver: SQLAlchemy 2.1 defaults plain postgresql:// to psycopg 3, which is not installed.
cat > /etc/mlflow.env <<ENVFILE
BACKEND_STORE_URI=postgresql+psycopg2://__MLFLOW_DB_USER__:${MLFLOW_DB_PASSWORD}@__MLFLOW_DB_HOST__:__MLFLOW_DB_PORT__/__MLFLOW_DB_NAME__
# The job executor (GenAI jobs, unused here) starts about 8 extra processes and runs a 2 GB instance out of memory.
MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false
ENVFILE
umask 022
set -x

# --backend-store-uri    : the PostgreSQL database (runs, params, metrics, model registry).
# --artifacts-destination: where the server stores artifacts. Clients upload them through
#                          the server, so they do not need S3 credentials for MLflow.
# --allowed-hosts "*"    : MLflow rejects requests whose Host header is not a private IP or
#                          localhost. The public IP is only known after launch, so every
#                          host is accepted here. The security group opens the port to
#                          every IP: the UI is public while the stack exists.
# --cors-allowed-origins "*": the UI page is served from the public IP, and MLflow blocks
#                          browser requests from any origin but localhost (403 on every
#                          POST). The server has no login, so this adds no new exposure.
cat > /etc/systemd/system/mlflow.service <<'UNIT'
[Unit]
Description=MLflow tracking server
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=/etc/mlflow.env
ExecStart=/opt/mlflow/bin/mlflow server --host 0.0.0.0 --port __MLFLOW_PORT__ --workers 2 --backend-store-uri ${BACKEND_STORE_URI} --artifacts-destination s3://__S3_BUCKET_NAME__/__MLFLOW_ARTIFACTS_PREFIX__ --allowed-hosts "*" --cors-allowed-origins "*"
Restart=always
RestartSec=5
# Also send MLflow's output to the console, so `aws ec2 get-console-output` shows its errors.
StandardOutput=journal+console
StandardError=journal+console

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now mlflow
