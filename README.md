# ml-deploy-reference

[![CI](https://github.com/pemariano/ml-deploy-reference/actions/workflows/ci.yml/badge.svg)](https://github.com/pemariano/ml-deploy-reference/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)

An end-to-end reference for taking a machine learning model from code to a running AWS service: **tested, containerized, deployed with reproducible scripts, and torn down with one command**.

The model is intentionally a placeholder (a scikit-learn `LogisticRegression` trained on synthetic data). The point of this project is everything *around* the model, which is what makes ML work reliably in production.

## What this project demonstrates

| Area | What is in the repo |
|---|---|
| **Serving** | AWS Lambda handler packaged as a container image, with strict input validation and safe error responses. In AWS it serves the **champion model**, downloaded from S3 |
| **Model lifecycle** | MLflow server on EC2 (RDS and S3 behind it). The deploy trains candidate models, logs every run, aliases the best one as `champion` and publishes it for the function to load |
| **Quality gates** | Unit tests (100% coverage of the application code), `ruff` lint and format, `shellcheck`, pre-commit hooks |
| **CI** | GitHub Actions: lint, tests with coverage, then builds the image and smoke-tests it through the Lambda Runtime Interface Emulator |
| **CD** | Manual, on-demand GitHub Actions workflow that deploys or destroys the stack. It authenticates to AWS with **OIDC**, so no access keys are stored anywhere |
| **Infrastructure** | Idempotent AWS CLI scripts, one per service (S3, RDS, EC2, ECR, IAM, Lambda, Function URL), plus a `destroy` script that leaves nothing behind |
| **Reproducibility** | Locked dependencies (`uv.lock`), pinned tool versions, and a step-by-step guide to recreate everything in a fresh AWS account |

## Architecture

```mermaid
flowchart LR
    Dev["Developer"] -->|"push / pull request"| CI["GitHub Actions CI<br/>ruff, shellcheck, pytest,<br/>image smoke test"]
    Dev -->|"manual run"| CD["GitHub Actions CD<br/>(OIDC, no stored keys)"]
    CD -->|"train 3 candidates,<br/>promote the best"| MLflow["MLflow server<br/>EC2 + RDS"]
    MLflow -->|"champion model<br/>and pointer"| S3[("Amazon S3")]
    CD -->|"build and push image"| ECR[("Amazon ECR")]
    ECR --> Lambda["AWS Lambda<br/>container image"]
    S3 -->|"download at cold start"| Lambda
    Client["Client"] -->|"POST features"| URL["Function URL"]
    URL --> Lambda
    Lambda --> Model["scikit-learn champion<br/>cached in memory"]
```

### Network: VPC, subnets and what lives outside them

```mermaid
flowchart TB
    Browser["Browser<br/>(any IP)"]
    Deployer["make deploy<br/>(laptop or CI)"]
    Client["Client"]

    subgraph AWS["AWS region"]
        subgraph VPC["Default VPC"]
            IGW["Internet gateway"]
            subgraph Subnets["Default subnets"]
                EC2["EC2: MLflow<br/>port 5000<br/>public IP<br/>mlflow-server-sg<br/>open to any IP"]
                RDS[("PostgreSQL (RDS)<br/>port 5432<br/>no public IP<br/>mlflow-db-sg<br/>only from the server")]
            end
        end

        subgraph Regional["Outside the VPC"]
            S3[("S3 bucket<br/>models and artifacts")]
            SSM["SSM<br/>DB password"]
            ECR[("ECR<br/>container image")]
            URL["Function URL<br/>(HTTPS)"]
            Lambda["Lambda function"]
        end
    end

    Browser -->|"HTTP :5000"| IGW
    Deployer -->|"log and promote"| IGW
    IGW --> EC2
    EC2 -->|":5432"| RDS
    EC2 -->|"instance role"| S3
    EC2 -->|"instance role"| SSM
    Deployer -->|"publish champion"| S3
    Deployer -->|"docker push"| ECR
    ECR -->|"image"| Lambda
    Client -->|"POST features"| URL --> Lambda
    Lambda -->|"cold start"| S3
```

Only the MLflow server and its database live in a VPC: the account's default VPC (172.31.0.0/16, created by AWS with the account), so the scripts create no VPC, subnet, route table or gateway. Both use the default subnets, which have a route to the internet gateway. What makes the database private is that it has no public IP and its security group only accepts the MLflow server's group. S3, SSM, ECR and Lambda are regional services: they are reached through public AWS endpoints and protected by IAM, not by the network. The Lambda is not attached to any VPC, so it reaches S3 directly and cannot reach the database or the MLflow server, which it never needs.

The Lambda never talks to MLflow: training and serving only meet in S3. [docs/mlflow-model-lifecycle.md](docs/mlflow-model-lifecycle.md) explains the flow, the network and how to swap the champion.

Request and response:

```text
POST  {"features": [1.0, -0.5, 2.3, 0.1]}   ->   200  {"prediction": 1, "probability": 0.7171, "model_version": "2"}
```

| Situation | Status | Body |
|---|---|---|
| Valid request | 200 | `{"prediction": 0 or 1, "probability": 0.xxxx, "model_version": "..."}` (`"placeholder"` for the model baked into the image) |
| Body is not valid JSON, or not a JSON object | 400 | `{"Error": "..."}` |
| `features` missing, empty, non-numeric, `NaN` or `Infinity` | 400 | `{"Error": "Field 'features' must be a non-empty list of finite numbers."}` |
| Wrong number of features | 400 | `{"Error": "Expected 4 features, got N."}` |
| Any unexpected failure | 500 | `{"Error": "Internal server error."}` (details only in the logs) |

## Engineering decisions
 
Not every choice here would be right in production. They are split in two groups: what I would keep in a production system, and what I simplified on purpose because this is a study project. The gaps the second group leaves are listed under [Known limitations](#known-limitations).
 
**Built to production standards**
 
- **Container image instead of a zip.** The scikit-learn and NumPy stack is large and has native dependencies, and the same image runs locally and in the cloud, so what is tested is what is deployed.
- **The model is cached in memory** (`ModelLoader`), so only a cold start reads it from the store, and warm invocations reuse it.
- **Client errors and server errors are kept apart.** Input is validated before inference (finite numbers, and the number of features read from the model itself) and bad input returns 400 with a useful message. Internal failures return a generic 500, with the detail only in the logs, so nothing internal leaks to the caller.
- **Training and serving are decoupled through a model store.** In AWS the store is an S3 bucket, and on a laptop it is a folder, behind one small interface. Training publishes an immutable file per model version and then a small pointer (`champion.json`). Writing one object is atomic, so a cold start never reads a half-updated model, and a rollback is just a pointer to an older version. The function needs read access to one prefix and nothing else, and an MLflow outage cannot take the API down.
- **The champion is chosen by a metric, not by hand.** Every candidate is trained on the same data split, logged to MLflow and registered. The best run among all runs (including earlier trainings) gets the `champion` alias, so a new candidate only takes over if it beats the current one.
- **No long-lived cloud credentials.** CD uses GitHub's OIDC tokens, and the AWS role only accepts tokens from this repository. Branches other than `main` deploy to separate `-test` resources. This is a study-project shortcut, and [the guide](docs/deploy-to-aws.md#55-test-a-branch-without-touching-the-main-environment) explains how it should be done in a real project (separate accounts and roles per environment, GitHub Environments, approval for production).
- **Idempotent deploy scripts.** Every step checks what already exists, so running it again updates instead of failing, and changing the function URL's auth type also fixes the permissions that go with it.
- **Reproducible builds.** Dependencies come from `uv.lock`, the `uv` image is pinned, and the pre-commit hook uses the same `ruff` version as CI.
- **Automated gates around the deploy.** CI runs lint, tests and a smoke test of the real image. CD runs the tests before deploying, and a post-deploy smoke test fails the run unless the function returns 200 with a prediction.

**Simplified because this is a study project**
 
- **A placeholder model baked into the image.** Running the image locally before pushing it is normal practice, and so is testing the same image in CI. What is not normal is the placeholder: a model trained on random data at build time so that `docker run` works without AWS. A company would never ship or even keep that. Local tests would use a small fixture model, or a model pulled from a development registry, and the real image never contains a model (the AWS deploy here already builds it that way). The real path to production is not "works on my laptop", but separate environments: dev, then a staging (homologation or pre-production) environment that runs the same image and the same promotion logic against production-like data, then production.
- **The training inside the deploy.** The candidates are trained on synthetic data by the machine that deploys, and the registry is created and destroyed with the stack, so the history of runs is lost on every cycle. In production, training would be its own pipeline on proper compute, triggered by new data or a schedule, with a persistent registry and a promotion gate (thresholds, human approval).
- **A public Function URL by default (`NONE`).** Anyone with the URL can call the function. It is acceptable here only because the stack is deployed, tested and destroyed within minutes. In production the URL would be private or behind API Gateway.
- **A small, unprotected MLflow server.** One EC2 instance, a minimal RDS database, plain HTTP, and the UI open to every IP with no login. It exists for the length of a demo. In production, I would use a managed MLflow, or a hardened service behind HTTPS and authentication, with a database that has backups and Multi-AZ.
- **Deploys are manual only.** The CD workflow runs only when started by hand, so no commit can create cloud resources or a bill (the MLflow server and its database are billed for every hour they exist), and a matching `destroy` action removes everything. In production, deploys would run automatically behind approvals and checks, across several environments.
- **AWS CLI scripts instead of infrastructure as code.** Each script is short and easy to read, which is good for learning how every service is wired. In production, Terraform or CDK would add state, drift detection and rollback.
- **One function, one environment, and a Function URL as the endpoint.** This keeps the setup small. In production, I would put API Gateway in front for authentication and throttling, and separate dev, staging and production.
- **A broad role for CI.** It has `AdministratorAccess`, because the deploy creates IAM roles and a least-privilege policy was not worth the effort here. In production, the policy would be narrowed to exactly what the deploy needs.
- **Memory and timeout are defaults, not measurements.** In production, they would come from load testing.

## Quick start (local, no AWS account needed)

Requirements: [uv](https://docs.astral.sh/uv/), Python 3.13 and [Docker](https://docs.docker.com/get-docker/).

```bash
git clone https://github.com/pemariano/ml-deploy-reference.git
cd ml-deploy-reference

make install      # install dependencies
make test         # unit tests with coverage (fails below 80%)
make build        # build the Lambda image (a placeholder model is trained inside it)
make run          # start the container on http://localhost:9000
make invoke       # in a second terminal: send a sample request
```

The container runs the Lambda Runtime Interface Emulator, so it behaves like the real service. Run `make help` to list every target.

The whole model lifecycle also works locally, with MLflow in a SQLite file and a folder as the model store (the same flow as in AWS, with no server):

```bash
make train-local-champion   # trains 3 candidates and promotes the best into ./model_store
make mlflow-ui-local  # the MLflow UI on http://127.0.0.1:5000
make run-champion     # serves that champion from the container (then `make invoke`)
```

There is also a small CLI that uses the same code:

```bash
uv run python cli.py train                                # publish a placeholder model
uv run python cli.py run-experiments --runs 3             # train candidates and log them to MLflow
uv run python cli.py promote                              # best run becomes the champion
uv run python cli.py predict --features "1.0,2.0,3.0,4.0"
```

The model store is a folder by default (`./model_store`). Use `--store s3://<bucket>` or the `MODEL_STORE_URI` variable to use a bucket.

## Deploy it to your own AWS account

The full, step-by-step guide is in **[docs/deploy-to-aws.md](docs/deploy-to-aws.md)**. It covers creating safe AWS credentials, deploying from your terminal or from GitHub Actions, testing, cleaning up, and a troubleshooting table.

In short:

```bash
make deploy         # S3, RDS, MLflow server, training, ECR, IAM role, Lambda and Function URL;
                    # the last line prints the MLflow UI address
make retrain        # trains new candidates and swaps the champion, no image build
make destroy        # deletes everything it created
```

An idle Lambda function costs nothing, but the MLflow server (EC2) and its database (RDS) are billed for every hour they exist (about US$ 0.04 per hour in `us-east-1`, see [docs/costs.md](docs/costs.md)), so deploy, try it and destroy in the same session. The first deploy takes about 15 to 20 minutes. The guide explains how to set a budget alert first.

[docs/costs.md](docs/costs.md) also covers what each service would cost per month, how the bill grows with data and traffic, the capacity of the Lambda function, and when moving to an always-on service (ECS on Fargate) would pay off.

## Project structure

```text
.
├── app/app.py                      # Lambda handler
├── src/
│   ├── config.py                   # central settings (names, alias, store URI), read from env vars
│   ├── model/                      # the model: dataset, classifier, loader, placeholder
│   ├── mlops/                      # training pipeline: MLflow handler, experiments, promotion
│   └── storage/                    # model store: interface, S3 store, local store, factory
├── cli.py                          # local CLI
├── tests/                          # pytest, given/when/then naming, same layout as src/
├── scripts/                        # AWS CLI deployment
│   ├── deploy.sh / destroy.sh      #   run all steps / remove everything
│   ├── retrain.sh                  #   new candidates and a champion swap, no image build
│   ├── setup_github_oidc.sh        #   one-time role for GitHub Actions
│   ├── common/                     #   config.sh (shared settings) and the MLflow server boot script
│   └── steps/                      #   one script per service, numbered in the order they run
│       ├── 01_iam.sh               #     roles of the Lambda function and of the MLflow server
│       ├── 02_s3.sh                #     bucket for models and MLflow artifacts
│       ├── 03_rds.sh               #     PostgreSQL database for MLflow
│       ├── 04_ec2_mlflow.sh        #     MLflow server (EC2) and security groups
│       ├── 05_train.sh             #     train candidates, promote and publish the champion
│       ├── 06_ecr.sh               #     repository, login, build, push
│       ├── 07_lambda.sh            #     function create or update
│       └── 08_function_url.sh      #     HTTPS endpoint and permissions
├── docs/deploy-to-aws.md           # how to reproduce the infrastructure
├── docs/mlflow-model-lifecycle.md  # how a model gets from a training run to the Lambda
├── docs/costs.md                   # costs per service, scaling, capacity, Lambda vs Fargate
├── .github/workflows/              # ci.yml and cd.yml (manual)
├── Dockerfile                      # AWS Lambda Python base image
├── Makefile                        # install, lint, test, build, run, train-local-champion, deploy, destroy
└── pyproject.toml, uv.lock         # dependencies, locked
```

## Tech stack

Python 3.13, scikit-learn, NumPy, Click, MLflow, boto3, pytest, ruff, pre-commit, uv, Docker, GitHub Actions, AWS Lambda, Amazon ECR, S3, EC2, RDS (PostgreSQL), SSM Parameter Store, IAM and the AWS CLI.

## Known limitations
 
This is a reference project, not a production system. These are the main gaps in the current version, grouped by area. Several of them are what the next section addresses.

**Serving**
 
- **Few controls on who can call it.** The function is exposed through a Function URL only: no API Gateway, throttling, API keys or WAF. With `FUNCTION_URL_AUTH_TYPE=NONE` anyone with the URL can call it and generate invocations.
- **A narrow API contract.** The handler accepts one event shape (a proxy-style event with a JSON string body), ignores `isBase64Encoded`, and has no CORS configuration. The 4-feature input is enforced at runtime but not published as a schema (for example OpenAPI) or versioned.
- **Sizing was not measured.** The model loads on the first request (cold start), and the 1024 MB memory and 30 s timeout were chosen without load testing.
- **A model swap needs a cold start.** The function loads the champion once per execution environment. `make retrain` forces new environments by changing the function configuration, but there is no TTL check, no canary and no automatic rollback.
- **One metric on one synthetic test set picks the champion.** There is no minimum threshold, no check against the model that is serving, and no human approval.

**Security**
 
- **The MLflow server is open to the whole internet over plain HTTP.** There is no TLS and no login, and `--allowed-hosts "*"` turns off MLflow's host header check because the public IP is only known after launch. The instance installs MLflow from PyPI on first boot: MLflow has the same version as in `uv.lock`, but its other packages are not pinned.
- **The CI role is broad.** It has `AdministratorAccess`, limited only by a trust policy that accepts tokens from this repository: on `main` by default, or on every branch when it is set up for branch testing (`DEPLOY_BRANCH='*'`). A least-privilege policy would be safer.
- **Supply chain checks are partial.** GitHub Actions are pinned by version tag, not by commit SHA. ECR scans images on push, but the pipeline does not read the results, and there is no automated dependency update.

**Observability and testing**
 
- **Minimal observability.** Logs are plain text, and there are no custom metrics, alarms or tracing beyond the CloudWatch defaults.
- **The AWS scripts are only linted.** `shellcheck` checks them and a real deploy exercises them, but there are no automated tests for them, and there are no load or contract tests.

**Infrastructure and delivery**
 
- **Shell scripts instead of infrastructure as code.** There is no state, no drift detection and no rollback: if a step fails halfway, you re-run it or destroy everything. There is a single environment, with no dev, staging or production separation.
- **CD gates are thin.** It runs the unit tests but does not require the CI run for that commit (lint, image smoke test) to have passed. If its post-deploy smoke test fails, the function stays on the new image: there is no automatic rollback.
- **Mixed architectures are handled by convention.** The runner is x86_64, so an `arm64` image is built under QEMU emulation (slow), and keeping the same architecture across deploys depends on the operator, because the scripts only set it when the function is created.

## What I would add next

- Load testing (k6 or Locust) to measure throughput, latency percentiles (p50, p95, p99), error rate and the cold start penalty as concurrency grows, and to size the memory and timeout from data. The billed duration per request is also the number that [docs/costs.md](docs/costs.md) assumes (20 ms): with it, the cost tables and the point where Fargate becomes cheaper can be redone with real values.
- Serve from ECS on Fargate only when the load test or the client's requirements call for it: a high and steady volume of light requests (from about 110 requests per second in the cost study), latency without cold starts, or requests that do not fit Lambda. It needs a web server (FastAPI) around the same prediction code, a load balancer and a task role. At today's traffic it would cost at least US$ 58 per month to stay up, against close to zero on Lambda.
- Observability: structured logs, CloudWatch alarms on errors and latency, and tracing.
- Close the loop from serving back to training: log every request (request id, time, features, prediction, model version, latency) to S3 in batches, not to the database in the request path. Join the true outcomes as they arrive, monitor drift between production and training data, and retrain from that data with the existing `run-experiments` and `promote` steps. With real data, this needs anonymization, a retention period and access control on the bucket.
- A persistent MLflow behind HTTPS and authentication (managed or self-hosted), with training as a separate pipeline on proper compute and a promotion gate with approval.
- Canary releases for model swaps with Lambda versions and aliases, and a periodic pointer check so warm instances pick up a new champion without a forced restart.
- Cap the cost of the public URL with reserved concurrency, then put API Gateway in front of the function for authentication, throttling and usage plans (US$ 1.00 to 3.50 per million requests, more than the Lambda itself costs here).
- Describe the infrastructure as code (Terraform or CDK) in place of the CLI scripts.

## License

Apache License 2.0. See [LICENSE](LICENSE).

## Author

Pedro Mariano · [GitHub](https://github.com/pemariano) · [LinkedIn](https://linkedin.com/in/pemariano)
