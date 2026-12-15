# How to deploy this project to AWS (MLflow, training and Lambda)

A step-by-step guide to reproduce the infrastructure of this repository in **your own AWS account**: from cloning the repo to a working Lambda function that serves a model trained and tracked with MLflow, and back to an empty account. How the model lifecycle works is explained in [mlflow-model-lifecycle.md](mlflow-model-lifecycle.md).

There are two ways to deploy. They use the same scripts and create the same resources:

| Path | Where it runs | Best for |
|---|---|---|
| **A. From your terminal** | Your machine (Docker + AWS CLI) | The first deploy, debugging, learning how each step works |
| **B. From GitHub Actions** (manual CD) | GitHub runners, signed in to AWS with OIDC | Repeatable deploys without storing any AWS key |

Nothing is ever deployed automatically: no push, merge or pull request touches AWS. You decide when to deploy and when to destroy.

## What gets created

| Resource | Created by | Purpose |
|---|---|---|
| S3 bucket `mlops-model-models-<account>-<region>` | `scripts/steps/02_s3.sh` | Holds the champion model (`models/`) and the MLflow artifacts (`mlflow-artifacts/`) |
| RDS PostgreSQL `mlops-model-mlflow-db` (private) | `scripts/steps/03_rds.sh` | Database of the MLflow server (runs, metrics, model registry) |
| SSM parameter `/mlops-model-mlflow/db-password` | `scripts/steps/03_rds.sh` | The generated database password (SecureString) |
| EC2 instance `mlops-model-mlflow`, its IAM role and two security groups | `scripts/steps/04_ec2_mlflow.sh` | MLflow server (UI, API and model registry) |
| Training runs and the `champion` alias | `scripts/steps/05_train.sh` | Candidate models in MLflow, and the best one published to S3 |
| ECR repository `mlops-model` | `scripts/steps/06_ecr.sh` | Stores the container image |
| IAM role `mlops-model-lambda-role` | `scripts/steps/01_iam.sh` | Lets the function run, write logs and read the champion model from S3 |
| Lambda function `mlops-model` | `scripts/steps/07_lambda.sh` | Runs the image |
| Function URL (public by default) | `scripts/steps/08_function_url.sh` | HTTPS endpoint of the function |
| CloudWatch log group `/aws/lambda/mlops-model` | Lambda, on first invocation | Function logs |
| OIDC provider and role `github-actions-mlops-deploy` (Path B only) | `scripts/setup_github_oidc.sh` | Lets GitHub Actions deploy without access keys |

An idle Lambda function costs nothing, but **the MLflow server does not**: the EC2 instance and the RDS database are billed for every hour they exist, and they keep existing until you destroy them: about US$ 0.04 per hour, or US$ 30 per month if forgotten (see [costs.md](costs.md)). The images in ECR, the bucket and the logs cost a little too. The destroy step removes all of it, so deploy, try it and destroy in the same session. See [Clean up](#7-clean-up).

## 1. Prerequisites

| Tool | Needed for | Check |
|---|---|---|
| [Git](https://git-scm.com/) | cloning, image tag (commit hash) | `git --version` |
| [uv](https://docs.astral.sh/uv/) and Python 3.13 | tests (`make test`) | `uv --version` |
| [Docker](https://docs.docker.com/get-docker/) with `buildx` | building and pushing the image (Path A) | `docker info` |
| [AWS CLI **v2**](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) | every AWS command | `aws --version` (must start with `aws-cli/2.`) |
| [GitHub CLI `gh`](https://cli.github.com/) (optional) | setting variables and triggering the workflow from the terminal | `gh --version` |

Install the AWS CLI with the official installer or `brew install awscli` on macOS. Do **not** install the `awscli` package from PyPI: it is v1, which these scripts do not support.

You also need an **AWS account** and, for Path B, a **GitHub account**.

## 2. Prepare your AWS account

Use a sandbox account for this, not one that runs production workloads: the deploy creates IAM roles, so the simplest setup uses `AdministratorAccess`.

1. **Create a budget alert** before creating anything: **Billing and Cost Management → Budgets → Create budget**. A "Zero spend" budget warns you as soon as any cost appears, and a monthly budget (for example US$ 5) warns you when you pass a limit.
2. **Know the free plan rule.** Enabling IAM Identity Center (next section) turns your account into an AWS Organization, and AWS may automatically upgrade an account on the Free Tier plan to a paid plan when that happens, which also ends the free credits. Read the current Free Tier terms first. If keeping the free plan matters more to you than temporary credentials, use the IAM user alternative in section 3.3.

## 3. Get AWS credentials on your machine

You need credentials that can create ECR repositories, IAM roles and Lambda functions.

### 3.1 Recommended: IAM Identity Center (SSO)

SSO gives the CLI **temporary credentials** after a browser login, so no long-lived access key is stored on your computer.

**In the AWS console (browser):**

1. **Enable Identity Center.** Search for *IAM Identity Center*, choose the region where it will live (note it down: it is your "SSO region") and click **Enable**, creating the AWS Organization if asked.
2. **Create a permission set.** Go to **Permission sets → Create permission set → Predefined → AdministratorAccess**. The default session lasts 1 hour; you can raise it to 8 hours to log in less often.
3. **Create your user.** Go to **Users → Add user** and fill in username, an e-mail you can access, and your name.
4. **Give the user access to your account.** Go to **AWS accounts**, select your account, click **Assign users or groups**, and choose your user and the `AdministratorAccess` permission set. If you cannot find that option, use the other route: **Users → your user → AWS accounts tab → Assign accounts**.
5. **Accept the invitation.** Open the e-mail, set your password and register an MFA authenticator app.
6. **Copy the access portal URL** from the Identity Center home page. It looks like `https://d-xxxxxxxxxx.awsapps.com/start`.

**In the terminal:**

```bash
aws configure sso
```

| Prompt | Answer |
|---|---|
| SSO session name | any name, for example `mlops-sso` |
| SSO start URL | the access portal URL from step 6 |
| SSO region | the region where you enabled Identity Center |
| SSO registration scopes | press Enter (default `sso:account:access`) |
| Configure AWS skills / MCP server for AI coding agents? | `n` (not needed here) |

Your browser opens: sign in with the user from step 3 and approve. Back in the terminal:

| Prompt | Answer |
|---|---|
| Account | select your account |
| Role | `AdministratorAccess` |
| Default client Region | for example `us-east-1` |
| Default output format | Enter, or `json` |
| Profile name | **`default`** |

Naming the profile `default` is what lets the scripts work without extra setup. If you accepted a long suggested name instead, either rename the header in `~/.aws/config` from `[profile <name>]` to `[default]`, or run `export AWS_PROFILE=<name>` in every new terminal.

When the session expires (`Token has expired`), renew it with `aws sso login`.

### 3.2 Check that it works

```bash
aws sts get-caller-identity
```

It must print JSON with your `Account` and an `Arn`. With SSO, the `Arn` contains `AWSReservedSSO_AdministratorAccess`.

### 3.3 Alternative: IAM user with access keys

Quicker to set up, but the key stays on your machine until you delete it. Never use the root user, enable MFA on the user, never commit the keys, and delete the key when you are done.

1. In the console, go to **IAM → Users → Create user** and attach `AdministratorAccess`.
2. Open the user, go to **Security credentials → Create access key** (use case: *Command Line Interface*) and save the keys.
3. In the terminal, run `aws configure` and enter the access key, the secret key and a default region (for example `us-east-1`).

Then check it with `aws sts get-caller-identity`.

## 4. Path A: deploy from your terminal

Make sure Docker is running and `aws sts get-caller-identity` works.

```bash
git clone https://github.com/<your-user>/ml-deploy-reference.git   # or your fork
cd ml-deploy-reference

make install      # installs the dependencies with uv (including MLflow, used by the training)
make test         # optional, but recommended: must pass before deploying
make deploy       # same as ./scripts/deploy.sh
```

The repository must be a git repository with at least one commit, because the image tag is the commit hash. If it is not, set `IMAGE_TAG=...` yourself.

The first `make deploy` takes about 15 to 20 minutes, mostly waiting for the database and for the MLflow server to install itself. `make deploy` runs eight steps in order. Each one can also be run on its own:

| Script | What it does |
|---|---|
| `scripts/steps/01_iam.sh` | Creates the two IAM roles: the Lambda execution role (write logs, read the champion model from S3) and the MLflow server role (MLflow artifacts in S3, read the database password) |
| `scripts/steps/02_s3.sh` | Creates the private S3 bucket for models and MLflow artifacts |
| `scripts/steps/03_rds.sh` | Creates the PostgreSQL database for MLflow (private, with a generated password) |
| `scripts/steps/04_ec2_mlflow.sh` | Creates the MLflow server on a small EC2 instance and waits until it answers |
| `scripts/steps/05_train.sh` | Trains 3 candidate models with random hyperparameters, logs them to MLflow, aliases the best one as `champion` and publishes it to S3 |
| `scripts/steps/06_ecr.sh` | Creates the ECR repository, logs Docker in, builds the image (without a model) and pushes it |
| `scripts/steps/07_lambda.sh` | Creates the function from the image, or updates it if it already exists |
| `scripts/steps/08_function_url.sh` | Creates the HTTPS Function URL (public by default) and prints it |

The number of each step is the order in which they run. One more script is used after the deploy: `scripts/retrain.sh` (`make retrain`) trains new candidates and swaps the champion without rebuilding the image. The deploy ends by printing the MLflow UI address (already in the "Model training" view) and a ready-to-copy `curl` command for the function.

The scripts are idempotent: after changing the code, run `make deploy` again to redeploy. Every script reads its settings from `scripts/common/config.sh`, which you can override with environment variables, for example:

```bash
AWS_REGION=sa-east-1 LAMBDA_ARCHITECTURE=x86_64 make deploy
```

Go to [Test the deployed function](#6-test-the-deployed-function) when it finishes.

## 5. Path B: deploy with GitHub Actions (manual CD)

The `CD (manual)` workflow (`.github/workflows/cd.yml`) runs the same scripts on a GitHub runner. It authenticates to AWS with **OIDC**: GitHub issues a short-lived token for each run, and AWS exchanges it for temporary credentials. No access key or secret is stored in GitHub.

### 5.1 Get the repository into your own GitHub account

Fork this repository (or push a copy to a new repository of yours). Then, if you forked it, open the **Actions** tab and enable workflows, because GitHub disables them on forks by default.

### 5.2 Create the AWS role that GitHub can assume (one time)

Run this on your machine, with the AWS credentials from section 3, replacing `<owner>/<repo>` with **your** repository exactly as it appears on GitHub (same capitalization):

```bash
GITHUB_REPO=<owner>/<repo> ./scripts/setup_github_oidc.sh
```

The script creates two things:

1. An **OIDC identity provider**, which tells AWS to trust tokens issued by GitHub Actions.
2. An **IAM role** (`github-actions-mlops-deploy`) whose trust policy only accepts tokens from **your repository, running on the `main` branch** (see [5.5](#55-test-a-branch-without-touching-the-main-environment) to accept other branches). Other repositories and forks are rejected.

It prints the **Role ARN** at the end, in the form `arn:aws:iam::<account-id>:role/github-actions-mlops-deploy`.

> The role is given `AdministratorAccess` to keep this sandbox setup simple, because the deploy creates IAM roles. The protection is the trust policy above. To narrow it, pass your own policy with `CI_POLICY_ARN=<arn>`. To trust a branch other than `main`, pass `DEPLOY_BRANCH=<branch>`; to trust every branch of your repository, pass `DEPLOY_BRANCH='*'`.

The script is safe to run again: it reuses what exists and refreshes the trust policy.

### 5.3 Tell GitHub which role to use

Create a repository **variable** (not a secret: the ARN is not sensitive) named `AWS_ROLE_ARN`:

- In the browser: **Settings → Secrets and variables → Actions → Variables tab → New repository variable**.
- Or with the GitHub CLI: `gh variable set AWS_ROLE_ARN --body "<role-arn>"`.

No other key or token is needed.

### 5.4 Run the workflow

Open **Actions → CD (manual) → Run workflow**, choose the `main` branch and fill the inputs. The button only appears when `cd.yml` exists on the default branch.

| Input | Options | Default | Notes |
|---|---|---|---|
| `action` | `deploy`, `destroy` or `deploy-test-destroy` | `deploy-test-destroy` | `deploy-test-destroy` destroys everything at the end, also when the deploy fails. To investigate a failure, use `deploy`, so the resources stay up |
| `aws_region` | any region | `us-east-1` | Use the same region for deploy and destroy |
| `arch` | `arm64` or `x86_64` | `arm64` | Must match the function that already exists |
| `auth_type` | `NONE` or `AWS_IAM` | `NONE` | `NONE` makes the Function URL public. It is the default only because this is a study project whose stack is deployed, tested and destroyed within minutes |

The same run from the terminal:

```bash
gh workflow run cd.yml -f action=deploy -f aws_region=us-east-1 -f arch=arm64 -f auth_type=NONE
```

A `deploy` run does this, in order: runs the tests, signs in to AWS with OIDC, builds and pushes the image, creates or updates the function, and **invokes it as a smoke test** that fails the run unless it returns `200` with a `prediction`. A `destroy` run deletes everything without asking for confirmation, because starting the workflow by hand is the confirmation.

The log of a `deploy` ends with the MLflow UI address and a `curl` command, with the real Function URL, that you can run from any computer while the stack exists.

**About the architecture.** The GitHub runner is `x86_64`. With `arch=arm64` it builds the image under QEMU emulation, which works but is slower. If you mostly deploy from GitHub Actions, using `x86_64` everywhere avoids the emulation. Keep the same architecture between deploys: the scripts only set it when the function is created, so changing it later means destroying and recreating the function.

### 5.5 Test a branch without touching the main environment

The workflow names every resource after the branch it runs on. On `main` the names are the usual ones (`mlops-model`, ...). On any other branch they get a `-test` suffix (`mlops-model-test`, `mlops-model-test-lambda-role`, `mlops-model-test-mlflow-db`, the bucket, and so on), so a test deploy lives next to the main one and never changes it.

One time, allow the other branches to assume the role:

```bash
GITHUB_REPO=<owner>/<repo> DEPLOY_BRANCH='*' ./scripts/setup_github_oidc.sh
```

Then, for each test:

1. Push your branch.
2. **Actions → CD (manual) → Run workflow**, choose your branch in "Use workflow from", and run `deploy` (or `deploy-test-destroy`).
3. Test the function and the MLflow UI.
4. Run `destroy` **from the same branch**. Running it from `main` would delete the main environment instead.
5. Open the pull request, merge, and deploy from `main`.

All branches share the single `-test` environment, so only test one branch at a time.

> **Why this is a shortcut.** This is a study project, so the separation is only by name. The role has `AdministratorAccess` and trusts every branch, which means the code of any branch could change the main environment too. In a real project I would do this instead:
>
> - Use a **separate AWS account** for staging (or at least a role restricted by IAM policy to the staging resources).
> - Use **one OIDC role per environment**, and `main` only for production.
> - Use **GitHub Environments** (`staging`, `production`), each with its own `AWS_ROLE_ARN`. The token subject then becomes `repo:<owner>/<repo>:environment:<name>`, so the trust policy must match that format.
> - Require **manual approval** on the `production` environment.
> - Promote the same tested version from staging to production, instead of rebuilding it.

## 6. Test the deployed function

Invoke it through the Lambda API (works with any auth type). Replace `us-east-1` if you used another region.

```bash
aws lambda invoke \
  --function-name mlops-model \
  --region us-east-1 \
  --cli-binary-format raw-in-base64-out \
  --payload '{"body": "{\"features\": [1.0, -0.5, 2.3, 0.1]}"}' \
  response.json

cat response.json
```

The terminal shows `{"StatusCode": 200, ...}`, which only means the invocation ran. The handler's answer is in `response.json`:

```json
{
  "statusCode": 200,
  "headers": {"Content-Type": "application/json"},
  "body": "{\"prediction\": 1, \"probability\": 0.7171, \"model_version\": \"2\"}"
}
```

The first call is slower (cold start: the function downloads the champion model from S3). Later calls are faster. `model_version` is the MLflow registry version of the champion that answered. The exact probability and version vary between deploys because the candidates are trained on random hyperparameters.

**Error paths**, which must both return `"statusCode": 400`:

```bash
# wrong number of features
aws lambda invoke --function-name mlops-model --region us-east-1 \
  --cli-binary-format raw-in-base64-out \
  --payload '{"body": "{\"features\": [1, 2]}"}' response.json && cat response.json

# body is not JSON
aws lambda invoke --function-name mlops-model --region us-east-1 \
  --cli-binary-format raw-in-base64-out \
  --payload '{"body": "not json"}' response.json && cat response.json
```

**Logs:**

```bash
aws logs tail /aws/lambda/mlops-model --region us-east-1 --since 10m
```

**Calling the Function URL.** By default it is public (`NONE`), so you can call it with `curl`. This default exists only because this is a study project: the stack is deployed, tested and destroyed within minutes, so a public endpoint is exposed for a very short time. In a real system the URL would be private (`AWS_IAM`) or sit behind an API Gateway.

```bash
curl -s -X POST "<function-url>" \
  -H "Content-Type: application/json" \
  -d '{"features": [1.0, -0.5, 2.3, 0.1]}'
```

Here the body is plain JSON, because the Function URL builds the event itself. Opening the URL in a browser sends a `GET` without a body, so you should see a `400` from the function instead of `Forbidden`, which already proves the access works.

A public URL can be called by anyone who knows it. To make it private, run `FUNCTION_URL_AUTH_TYPE=AWS_IAM ./scripts/steps/08_function_url.sh` (the public permissions are removed and a plain `curl` gets `403 Forbidden`), or destroy the stack right after testing.

## 7. Clean up

Delete everything the deploy created: the function and its URL, the CloudWatch log group, the ECR repository with all its images, the IAM roles, the MLflow server, the database, the security groups, the SSM parameter and the S3 bucket with all its models. **The MLflow history (runs and registry) is deleted too**: each deploy starts a new one. Deleting the database takes a few minutes.

```bash
make destroy              # asks you to type the function name to confirm
# YES=1 make destroy      skips the confirmation
```

Or run the **CD (manual)** workflow with `action=destroy` and the same `aws_region` you deployed to.

Verify that nothing is left:

```bash
aws lambda list-functions --query 'Functions[].FunctionName'
aws ecr describe-repositories --query 'repositories[].repositoryName'
aws ec2 describe-instances --filters Name=instance-state-name,Values=running --query 'Reservations[].Instances[].Tags[?Key==`Name`].Value'
aws rds describe-db-instances --query 'DBInstances[].DBInstanceIdentifier'
aws s3 ls | grep mlops-model
```

**Remove the GitHub OIDC access (Path B).** The OIDC provider and the role cost nothing and are intentionally not removed by `destroy`, because the workflow needs them. To remove them for good:

```bash
aws iam detach-role-policy \
  --role-name github-actions-mlops-deploy \
  --policy-arn arn:aws:iam::aws:policy/AdministratorAccess

aws iam delete-role --role-name github-actions-mlops-deploy

aws iam delete-open-id-connect-provider \
  --open-id-connect-provider-arn arn:aws:iam::<account-id>:oidc-provider/token.actions.githubusercontent.com
```

The provider is shared by the whole account: skip the last command if another project of yours uses GitHub OIDC.

## 8. Settings reference

Defaults live in `scripts/common/config.sh`, which is committed, so a fresh clone and the CI work without any extra file. Override any of them with an environment variable, for example `AWS_REGION=sa-east-1 make deploy`. The CD workflow does the same with its `env:` block.

| Variable | Default | Meaning |
|---|---|---|
| `AWS_REGION` | `us-east-1` | Region for all resources. Use the same one to destroy |
| `LAMBDA_FUNCTION_NAME` | `mlops-model` | Lambda function name |
| `ECR_REPOSITORY_NAME` | `mlops-model` | ECR repository name |
| `LAMBDA_ROLE_NAME` | `mlops-model-lambda-role` | Lambda execution role name |
| `LAMBDA_MEMORY_MB` | `1024` | Lambda memory (CPU scales with it) |
| `LAMBDA_TIMEOUT_S` | `30` | Lambda timeout in seconds |
| `LAMBDA_ARCHITECTURE` | `arm64` | `arm64` or `x86_64`. The image and the function always use the same one |
| `FUNCTION_URL_AUTH_TYPE` | `NONE` | Function URL: `AWS_IAM` (private) or `NONE` (public) |
| `IMAGE_TAG` | git short commit hash | Image tag. Set it if you are not in a git repository |
| `S3_BUCKET_NAME` | `<ECR_REPOSITORY_NAME>-models-<account>-<region>` | S3 bucket for the champion model and MLflow artifacts |
| `MLFLOW_RESOURCE_PREFIX` | `<LAMBDA_FUNCTION_NAME>-mlflow` | Prefix of the MLflow resources (instance, database, groups, role) |
| `MLFLOW_PORT` | `5000` | Port of the MLflow server |
| `MLFLOW_EC2_INSTANCE_TYPE` | `t4g.small` | EC2 type of the MLflow server. Must be arm64 (Graviton) |
| `MLFLOW_DB_INSTANCE_CLASS` | `db.t4g.micro` | RDS instance class of the MLflow database |
| `TRAIN_RUNS` | `3` | Candidate models trained on each deploy and on each `make retrain` |

Rarely changed (also in `config.sh`): `MODELS_PREFIX` and `MLFLOW_ARTIFACTS_PREFIX` (bucket folders), `MLFLOW_DB_ENGINE`, `MLFLOW_DB_STORAGE_GB`, `MLFLOW_DB_NAME`, `MLFLOW_DB_USER`, `MLFLOW_DB_PORT`, `MLFLOW_SERVER_AMI_PARAM`, and the names of the inline IAM policies.

Variables used only by `scripts/setup_github_oidc.sh`:

| Variable | Default | Meaning |
|---|---|---|
| `GITHUB_REPO` | (required) | Your repository as `owner/name` |
| `CI_ROLE_NAME` | `github-actions-mlops-deploy` | Name of the role GitHub assumes |
| `DEPLOY_BRANCH` | `main` | Only workflows running on this branch can assume the role (`*` accepts every branch of your repository) |
| `CI_POLICY_ARN` | `arn:aws:iam::aws:policy/AdministratorAccess` | Permissions of that role |

## 9. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `docker: command not found`, or cannot connect to the Docker daemon | Install Docker and start it before `make deploy` |
| `aws: command not found` | Install AWS CLI v2 (section 1) |
| `NoCredentials` or `Unable to locate credentials` | The profile is not named `default`. Run `aws configure list-profiles`, then rename it in `~/.aws/config` or `export AWS_PROFILE=<name>`, then `aws sso login` |
| `Token has expired` | Run `aws sso login` |
| `Permission denied` when running a script | The execute bit is missing. Run `chmod +x scripts/*.sh scripts/steps/*.sh` |
| `GITHUB_REPO: Set GITHUB_REPO=owner/repo` | Pass the variable: `GITHUB_REPO=<owner>/<repo> ./scripts/setup_github_oidc.sh` |
| `Repository variable AWS_ROLE_ARN is empty or missing` (or `Could not load credentials from any providers`) | Create `AWS_ROLE_ARN` as a **repository variable**, not a secret and not inside an Environment (section 5.3) |
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` | The role's trust policy rejected the token. `GITHUB_REPO` does not match your repository exactly, or the workflow ran on a branch other than `DEPLOY_BRANCH`. Run `setup_github_oidc.sh` again with the right values |
| The **Run workflow** button does not appear | `cd.yml` must exist on the default branch, and Actions must be enabled (forks start with Actions disabled) |
| `Forbidden` when opening the Function URL | The URL was switched to `AWS_IAM`. Use `aws lambda invoke`, or `FUNCTION_URL_AUTH_TYPE=NONE ./scripts/steps/08_function_url.sh` to make it public again |
| `404 page not found` on `http://localhost:9000` | Normal for the local emulator: it only accepts `POST` on `/2015-03-31/functions/function/invocations` (use `make invoke`) |
| Lambda rejects the image (unsupported media type) | Build with `--provenance=false`, which `06_ecr.sh` already does |
| The function fails to start after deploy | The image architecture does not match the function. Keep `LAMBDA_ARCHITECTURE` the same for build and function, or destroy and recreate it |
| `MLflow did not become healthy in time` | The server installs itself on first boot. Read what happened with `aws ec2 get-console-output --instance-id <id> --latest --output text`: the usual causes are a package that failed to install or the database not reachable |
| The MLflow UI shows "Let's improve your agent with MLflow" and no runs | The UI opened in its **GenAI** view. Click **Model training** at the top of the sidebar (the browser remembers it), or open the link the deploy prints, which ends in `?workflowType=machine_learning` |
| The MLflow UI shows `Request error` / `INTERNAL_ERROR` on the runs page | The server rejects browser requests from origins it does not allow (403 in its log). The server must start with `--cors-allowed-origins`; it is set in `scripts/common/mlflow_server_first_boot.sh.tpl`. Destroy and deploy again so the instance boots with it |
| `MLflow did not become healthy in time` | Read the server log, which also has MLflow's own output: `aws ec2 get-console-output --instance-id <id> --latest --output text` (the deploy prints the exact command). The instance has no SSH. Run the `deploy` action, not `deploy-test-destroy`, so the instance is still there to read |
| `Connection timed out` when opening the MLflow UI | The server is still installing itself (first boot takes a few minutes), or the instance was stopped and started, which gives it a new public IP. Look up the current IP of `mlops-model-mlflow` in the EC2 console |
| The Lambda returns 500 and the logs say `No champion found` | The training step did not publish a champion. Run `./scripts/steps/05_train.sh` and invoke again |
| The Lambda returns 500 and the logs say `AccessDenied` | The function role cannot read the bucket. Run `./scripts/steps/01_iam.sh` to sync its S3 policy |
| `BucketAlreadyExists` | Bucket names are global and this one belongs to someone else. Set `S3_BUCKET_NAME=<something unique>` before deploying |
| The deploy ran but I see old code | Check `aws lambda get-function --function-name mlops-model --query Code.ImageUri`: the tag must be your latest commit hash. Commit first, then deploy |
