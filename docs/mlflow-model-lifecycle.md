# Model lifecycle with MLflow

How a model gets from a training run to the Lambda function, what runs where, how to swap the model that is being served, and how to do all of it on your laptop. For the commands that create the AWS resources, see [deploy-to-aws.md](deploy-to-aws.md).

## The idea

Training and serving are two separate things that only meet in a **model store**. In AWS the store is an S3 bucket. On your laptop it is a folder.

```mermaid
flowchart LR
    subgraph Train["Training (CD runner or your terminal)"]
        Exp["cli.py run-experiments<br/>N runs, random hyperparameters"]
        Pro["cli.py promote<br/>best run gets the champion alias"]
    end

    subgraph MLflow["MLflow server (EC2)"]
        Srv["Tracking and registry"]
    end

    DB[("RDS PostgreSQL<br/>runs, metrics, registry")]
    S3[("Model store: S3 bucket<br/>models/vN/model.joblib<br/>models/champion.json")]
    Lambda["AWS Lambda<br/>reads champion.json at cold start"]

    Exp -->|"params, metrics, model"| Srv
    Pro -->|"query runs, set alias"| Srv
    Srv --> DB
    Pro -->|"publish champion"| S3
    S3 -->|"download and cache"| Lambda
```

- **MLflow** is where candidates are compared. It records every run and keeps the model registry, with the `champion` alias on the winner.
- **The model store** is the contract between training and serving. Training writes an immutable file per version (`models/vN/model.joblib`) and then a pointer (`models/champion.json`). Serving reads the pointer and downloads the file it names.
- **The Lambda never talks to MLflow.** It only needs read access to the bucket, it does not run inside a VPC, and an MLflow outage cannot take the API down.

## How the code is organized

```text
src/
  config.py          MlflowSettings, ModelStoreSettings and ModelStoreLayout: names, aliases and the store URI, read from env vars
  model/                     The model itself. Knows nothing about MLflow, S3 or disk
    dataset.py                 synthetic data and the train/test split
    classifier_model.py        fit, evaluate and predict
    loader.py                  ModelLoader: fetches the champion once and keeps it in memory
    placeholder.py             publishes a placeholder champion (used by the Docker build)
  mlops/                     The training pipeline
    mlflow_handler.py          the only place that imports mlflow
    run_experiments.py             ExperimentRunner: trains candidates and logs them
    model_promotion.py               ChampionPromoter: picks the best run and publishes it
  storage/                   Where champions live
    model_store_interface.py   ModelStoreInterface: publish and fetch_champion
    champion_handler.py                ChampionPointer, ChampionModel, ChampionNotFoundError
    s3_model_store.py          S3ModelStore
    local_model_store.py       LocalModelStore (same layout, in a folder)
    factory.py                 build_store: chooses the store from MODEL_STORE_URI
```

The store is chosen by one setting, `MODEL_STORE_URI`:

| Value | Store |
|---|---|
| `s3://my-bucket` | `S3ModelStore` (what the Lambda uses in AWS) |
| `file:///var/task/model_store` or `model_store` | `LocalModelStore` (the default is the `./model_store` folder) |

The MLflow code is the same with SQLite or with a server: only `MLFLOW_TRACKING_URI` changes. EC2 and RDS exist only in the deploy scripts, not in the Python code.

## What happens on a deploy

1. `01_iam.sh` creates the roles of the Lambda function and of the MLflow server.
2. `02_s3.sh` creates the bucket.
3. `03_rds.sh` creates the database (the slowest step).
4. `04_ec2_mlflow.sh` starts an EC2 instance that installs MLflow and runs it as a service, connected to the database and to the bucket.
5. `05_train.sh` runs `cli.py run-experiments` (3 candidates with random `C` and `class_weight`, all on the same data) and then `cli.py promote`.
6. `06_ecr.sh`, `07_lambda.sh` and `08_function_url.sh` build the image **without a model**, create the function with `MODEL_STORE_URI=s3://<bucket>`, and expose it.

On a cold start the function reads `models/champion.json`, downloads the file it points to into `/tmp`, loads it, and caches it in memory. Warm invocations do not touch S3. The response includes `model_version`, so you can see which champion answered.

## Running everything locally

No AWS account, no server:

```bash
make train-local-champion   # trains 3 candidates (MLflow in ./mlflow.db) and promotes the best into ./model_store
make mlflow-ui-local  # opens the MLflow UI on http://127.0.0.1:5000
make build            # builds the image; it also has a placeholder champion baked in
make run-champion     # runs the container serving the champion in ./model_store
make invoke           # in another terminal
```

`make run` (without `-champion`) serves the placeholder that is baked into the image, and the response reports `"model_version": "placeholder"`.

## How the champion is chosen

`promote` looks at **all** runs of the experiment, including runs from earlier trainings, and picks the one with the highest `roc_auc`. A new candidate only becomes the champion if it beats the current one. If nothing beats it, the pointer is written again with the same version and nothing changes for the callers.

## Swapping the model

```bash
make retrain    # same as ./scripts/retrain.sh
```

It trains `TRAIN_RUNS` new candidates, promotes the best of all runs, and then changes an environment variable of the function. Lambda keeps "warm" execution environments that already hold the old model in memory. A configuration change makes Lambda discard them, and the next request starts a fresh environment (a cold start) that reads `champion.json` again. The variable (`CHAMPION_REFRESHED_AT`) is never read by the code: changing any variable is what matters. No image is built.

Why the files are immutable and only `champion.json` changes: uploading several files is not atomic, and a cold start could read half of the old model and half of the new one. Writing a single small object is atomic, and a rollback is just a pointer to an older version.

## Opening the MLflow UI in AWS

The MLflow port is open to every IP while the stack exists, so the UI opens from any browser. The last line of `make deploy` (or of the CD log) prints the address, `http://<public-ip>:5000`. The address is also the public IP of the instance `mlops-model-mlflow` in the EC2 console.

MLflow has no login, so anyone who finds the address can read the runs and write new ones. A run with a fake, very high metric would be picked by `promote`, and its model (a pickle) would be loaded by the machine that deploys and by the Lambda. That is accepted here because the server lives for minutes: deploy, look, destroy.

If the deploy ran on GitHub Actions with `deploy-test-destroy`, the stack is gone before you can look at it. Use the `deploy` action, open the UI, then run `destroy`.

## Network

| From | To | How |
|---|---|---|
| Deploy machine (laptop or runner) | MLflow server, port 5000 | HTTP; the security group accepts every IP |
| Deploy machine | S3 | AWS credentials (OIDC on GitHub Actions) |
| MLflow server | RDS, port 5432 | The database security group accepts only the MLflow server's group |
| MLflow server | S3 | Instance role (`mlflow-artifacts/` read and write) |
| Lambda | S3 | Execution role (`models/` read only) |
| Client | Lambda | Function URL |
| Any browser | MLflow server, port 5000 | HTTP; the security group accepts every IP |
| Lambda | MLflow or RDS | No connection at all |

Everything lives in the account's default VPC, so no VPC, route table or gateway is created. The database has no public address.

## Limits of this setup

- The MLflow server speaks plain HTTP and has no login. Anyone on the internet can reach it, and `--allowed-hosts "*"` turns off MLflow's host header check because the public IP is only known after launch. This is acceptable for a server that exists for minutes or hours, not for a long-lived one.
- The training runs on the machine that deploys, which is fine for a model this small. In production it would be a separate job on proper compute (see the README).
- The history is deleted with the stack, by design. Keep the bucket and the database out of `destroy.sh` if you want to keep it.
- `scripts/steps/04_ec2_mlflow.sh` and `scripts/common/mlflow_server_first_boot.sh.tpl` install MLflow from PyPI on first boot without pinning a version, so a rebuilt server can differ from an older one.
