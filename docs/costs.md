# Costs and capacity

What this project costs on AWS, how the bill grows with data and traffic, what an always-on alternative (ECS on Fargate) would cost, and how much load the current setup can take. For the commands that create and remove the resources, see [deploy-to-aws.md](deploy-to-aws.md).

## Before you read the numbers

- **Prices are on-demand prices for `us-east-1`, read from the AWS Price List API on 14/12/2026, without taxes.** To check a price again: `aws pricing get-products --region us-east-1 --service-code AmazonEC2 --filters ...`. Other regions cost more: in `sa-east-1` (Sao Paulo) the `t4g.small` costs US$ 0.0268/h (1.6 times) and the `db.t4g.micro` US$ 0.034/h (2.1 times).
- **A month is 730 hours.**
- **Free tier is ignored**, except in one column of the Lambda table. The [Lambda pricing page](https://aws.amazon.com/lambda/pricing/) says the free tier includes 1 million requests and 400,000 GB-seconds per month. New accounts get US$ 100 in credits, and up to US$ 100 more ([AWS Free Tier](https://aws.amazon.com/free/)).
- **The Lambda numbers assume a warm request takes 20 ms.** This is an assumption, not a measurement. Measure yours: every invocation writes a `REPORT` line with `Billed Duration` to CloudWatch Logs. The run time part of the cost scales linearly with it.

## How the project is meant to run

The project is never left online: `make deploy`, try it, `make destroy`. Billed by the hour, the current setup costs:

| Resource | Size | Per hour (US$) |
| --- | --- | --- |
| EC2 (MLflow server) | `t4g.small` | 0.0168 |
| Public IPv4 address of the EC2 | 1 address | 0.0050 |
| RDS PostgreSQL (MLflow database) | `db.t4g.micro`, single-AZ | 0.0160 |
| EBS (EC2 disk) and RDS storage | 8 GB gp3 + 20 GB | 0.0040 |
| Lambda, S3, ECR, CloudWatch Logs | idle | about 0 |
| **Total** | | **about 0.042** |

A session of 1 or 2 hours costs about US$ 0.04 to 0.08. A deploy that is forgotten for a month costs about US$ 30.50, which is why the budget alert in [deploy-to-aws.md](deploy-to-aws.md) matters.

## Fixed cost per month, if it stayed online

What each service costs in a month with the current sizes and almost no traffic.

| Service | What is billed | Price | Per month (US$) |
| --- | --- | --- | --- |
| EC2 `t4g.small` | instance hours | US$ 0.0168/h | 12.26 |
| EBS gp3, 8 GB (root disk of the Amazon Linux 2023 AMI) | disk of the EC2 | US$ 0.08/GB-month | 0.64 |
| Public IPv4 | the EC2 address | US$ 0.005/h | 3.65 |
| RDS `db.t4g.micro` | instance hours | US$ 0.016/h | 11.68 |
| RDS storage, 20 GB (gp2 and gp3 cost the same) | allocated, not used | US$ 0.115/GB-month | 2.30 |
| S3 | a few MB of models and artifacts | US$ 0.023/GB-month | < 0.01 |
| ECR | the images of each deploy | US$ 0.10/GB-month | size of the images x 0.10 |
| Lambda + Function URL | no requests | per request only | 0 |
| CloudWatch Logs | a few MB | US$ 0.50/GB ingested, US$ 0.03/GB-month stored | < 0.01 |
| **Total** | | | **about 30.50 + ECR** |

- Almost the whole bill is the MLflow server and its database. Serving the model costs nothing while nobody calls it.
- The size of the image in ECR was not measured. After a deploy, check it with `aws ecr describe-images --repository-name mlops-model --query 'imageDetails[].imageSizeInBytes'`.
- The AWS price list for Lambda has no item for function URLs: the requests are billed as Lambda requests.
- IAM and the OIDC role have no charge. The database password is a standard SSM parameter.

## How the fixed costs grow

### S3 (models, MLflow artifacts, training data)

Storage grows linearly (US$ 0.023/GB-month for the first 50 TB, US$ 0.022 for the next 450 TB), and the Lambda only reads the model at a cold start.

| Data stored | Per month (US$) |
| --- | --- |
| 1 GB | 0.02 |
| 100 GB | 2.30 |
| 1 TB | 23.55 |
| 10 TB | 235.52 |

- The model of this project is a few KB per version, so it will not grow in any meaningful way. S3 grows when the artifacts are big (deep learning checkpoints, datasets logged with each run).
- Requests: US$ 0.005 per 1,000 writes (PUT, COPY, POST, LIST) and US$ 0.0004 per 1,000 reads (GET). A training job that logs thousands of files per run starts to show here.
- Data sent to the internet costs US$ 0.09/GB for the first 10 TB of the month (after the free allowance).
- At scale, a lifecycle rule that moves old versions to S3 Standard-Infrequent Access (US$ 0.0125/GB-month), or deletes them, is the usual lever.

### RDS (MLflow metadata)

MLflow stores only metadata in the database: params, metrics, tags and the registry. Storage grows slowly; the instance class is what moves the bill.

| Change | Per month (US$) |
| --- | --- |
| Current: `db.t4g.micro` + 20 GB | 13.98 |
| `db.t4g.small` (US$ 0.032/h) | 23.36 + storage |
| `db.t4g.medium` (US$ 0.065/h) | 47.45 + storage |
| Each extra 100 GB of storage | 11.50 |
| Multi-AZ (a standby in another zone): `db.t4g.micro` at US$ 0.032/h, storage at US$ 0.23/GB-month | 27.96 (double) |
| Backup or snapshot storage above the free allowance | US$ 0.095/GB-month |

- What makes the database bigger is many metrics logged per step (`log_metric` inside a training loop) and many users loading the UI at the same time.
- `t4g` is a burstable class: if the CPU stays above the baseline for long, RDS bills extra CPU credits at US$ 0.075 per vCPU-hour.
- The project turns automated backups off (`--backup-retention-period 0`), so it pays nothing for backups.

### EC2 (MLflow server)

| Change | Per month (US$) |
| --- | --- |
| Current: `t4g.small` (US$ 0.0168/h) | 12.26 |
| `t4g.medium` (US$ 0.0336/h) | 24.53 |
| `t4g.large` (US$ 0.0672/h) | 49.06 |

The server does not serve predictions, so it grows with the number of people using the UI and runs logged at the same time, not with the traffic of the model. A larger instance is also the fix if the GenAI job executor is ever turned back on, which ran out of memory on the `t4g.small`.

## Lambda: cost per scenario

Lambda on arm64 bills per request (US$ 0.20 per million) and per GB-second of run time (US$ 0.0000133334 for the first 7.5 billion GB-seconds of the month). With 1,024 MB and 20 ms per request, **a million requests cost about US$ 0.47**. A request that runs 1 second at this memory size costs about US$ 0.0000135.

| Scenario | Requests per month | Without free tier (US$) | With free tier (US$) |
| --- | --- | --- | --- |
| Today: a few requests per deploy session | tens | 0.00 | 0.00 |
| One request per minute | 44 thousand | 0.02 | 0.00 |
| 1 request per second, all day | 2.6 million | 1.23 | 0.33 |
| 10 requests per second | 26 million | 12.26 | 6.73 |
| 50 requests per second | 131 million | 61.32 | 55.79 |
| 100 requests per second | 263 million | 122.64 | 117.11 |
| 1,000 requests per second | 2.6 billion | 1,226.40 | 1,220.87 |

- Cold starts are not in the table. They depend on how often new environments start and on how long each one takes, and neither was measured.
- API Gateway, if added for API keys, throttling or a custom domain, would cost US$ 1.00 (HTTP API) or US$ 3.50 (REST API) per million requests, more than the Lambda itself in this project.
- CloudWatch Logs grows with traffic: US$ 0.50 per GB ingested and US$ 0.03 per GB-month stored. A retention policy on the log group keeps storage from piling up.
- A heavier model costs more in a linear way: 200 ms per request instead of 20 ms makes the run time part 10 times larger.

## Always-on alternative: ECS on Fargate

### Fargate or Kubernetes

**ECS on Fargate is the natural next step.** It runs the same container image, there are no servers or cluster to manage, and it removes the Lambda limits (maximum run time, memory, cold starts). Kubernetes (EKS) only pays off when the company already runs a cluster and the model has to live inside it: the EKS control plane alone costs US$ 0.10/h (US$ 73 per month), before any node, and it adds a lot to learn and operate. That is why this document only prices Fargate.

### Both are always on

Yes. Unlike Lambda, neither scales to zero on its own:

- **Fargate** bills each task per second, with a 1-minute minimum ([Fargate pricing](https://aws.amazon.com/fargate/pricing/)), for as long as it runs, whether or not it receives requests. An ECS service keeps the number of tasks you ask for running 24 hours a day. It can scale with load, but not from zero when a request arrives; going to zero means setting the task count to 0 yourself or on a schedule.
- **EKS** bills the control plane every hour it exists, plus the nodes (EC2 instances that are always on) or the Fargate pods.

### What a minimal Fargate setup costs

Two tasks in two Availability Zones (so one zone failure does not take the model down) behind an Application Load Balancer, arm64:

| Item | Price | Per month (US$) |
| --- | --- | --- |
| 2 tasks of 0.5 vCPU and 1 GB | US$ 0.03238/vCPU-h, US$ 0.00356/GB-h | 28.84 |
| Application Load Balancer, fixed hourly part | US$ 0.0225/h | 16.43 |
| ALB capacity units (assuming 1 LCU, a low traffic level) | US$ 0.008/LCU-h | 5.84 |
| Public IPv4 of the ALB (one per zone) | US$ 0.005/h each | 7.30 |
| Public IPv4 of the tasks, if they run in public subnets | US$ 0.005/h each | 7.30 |
| **Total** | | **58.40 to 65.70** |

- A single task of 0.25 vCPU and 0.5 GB, with no load balancer, costs US$ 7.21 per month, but it has no fixed address, no health checks and no redundancy. It is fine for a test, not for a client.
- Tasks in private subnets avoid their public IPs but need a NAT Gateway (US$ 0.045/h, or US$ 32.85 per month, plus US$ 0.045/GB) or VPC interface endpoints for ECR, S3 and CloudWatch (US$ 0.01 per endpoint-hour, or US$ 7.30 per month, plus US$ 0.01/GB).
- The application would also change: Fargate runs a web server (for example FastAPI with Uvicorn), not a Lambda handler.

### Where the lines cross

At US$ 58 to 66 per month, the Fargate setup costs the same as 125 to 141 million Lambda requests per month, or **about 50 requests per second sustained** for this model at 20 ms. Below that, Lambda is cheaper; above it, Fargate is, as long as a few small tasks can take the load. The crossing comes sooner when each request takes longer (a heavier model) and later when traffic comes in bursts with long idle periods, which Lambda does not bill. Cost is rarely the only reason to move: latency without cold starts, long requests or a steady high volume usually decide first.

## Capacity of the current setup

Limits from the [Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html), [scaling](https://docs.aws.amazon.com/lambda/latest/dg/scaling-behavior.html) and [memory](https://docs.aws.amazon.com/lambda/latest/dg/configuration-memory.html) pages.

### Lambda

- **Concurrency.** Each execution environment handles one request at a time. The account has a quota of 1,000 concurrent executions per region by default, shared by all functions. AWS says new accounts have a reduced quota, without giving the number. Check yours with `aws lambda get-account-settings` (`ConcurrentExecutions`) and ask for more in Service Quotas.
- **Throughput.** Requests per second is about concurrency divided by duration. At 20 ms, one environment handles about 50 requests per second, so a quota of 1,000 gives about 50,000 per second, and a quota of 10 about 500. Above that, Lambda returns HTTP 429.
- **Scaling speed.** Each function can add up to 1,000 environments every 10 seconds. Each new environment pays a cold start, so a sudden spike sees slower responses first.
- **Limits per request.** 6 MB of request and of response for synchronous calls, the timeout configured in this project of 30 seconds (the maximum is 30 minutes), and up to 10,240 MB of memory.
- **CPU.** CPU is proportional to memory: 1,769 MB gives the equivalent of one vCPU, so the current 1,024 MB gives a bit more than half. For a CPU-bound model, more memory can make each request cheaper by making it faster.

### MLflow server and database

They are not in the prediction path: the Lambda reads the model from S3, so their size does not limit how many predictions the service can serve. The default `max_connections` of RDS PostgreSQL is `LEAST(DBInstanceClassMemory/9531392, 5000)`, which gives at most about 112 connections for the 1 GiB of the `db.t4g.micro` ([RDS quotas](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/CHAP_Limits.html)). That and the `t4g.small` are enough for one person and a CD job training a few models. Many users or parallel training jobs would need larger sizes, as in the tables above.

## Practical notes

- **The Function URL is public (`FUNCTION_URL_AUTH_TYPE=NONE`), so anyone with the URL can make you pay.** Reserved concurrency works as a cost ceiling: with `aws lambda put-function-concurrency --function-name mlops-model --reserved-concurrent-executions 10`, the function never runs more than 10 requests at once, which at 20 ms caps the bill at about US$ 0.84 per hour of constant abuse. For a real client, use `AWS_IAM` auth or API Gateway with API keys and throttling.
- **The budget alert is the safety net** for anything the destroy step misses or a deploy that is left running. Set it before the first deploy.
- **Check that the destroy step worked**, mainly the RDS instance (it takes a few minutes to delete) and the EC2 instance, in the AWS console or with `aws rds describe-db-instances` and `aws ec2 describe-instances`.
- **Arm64 (Graviton) is cheaper**, and all the defaults of this project use it: 20% on Lambda run time, 19% on EC2 (`t4g.small` against `t3.small`) and 11% on RDS (`db.t4g.micro` against `db.t3.micro`).
- **Measure before you size.** The Lambda numbers depend on the 20 ms assumption. A load test (listed in the README under next steps) gives the real duration, the cold start time and the error rate under load, and with those the tables can be recalculated.
- **Savings Plans and Reserved Instances** lower the price of always-on compute in exchange for a 1 or 3 year commitment. They make no sense for a project that is destroyed after each session, but they change the comparison with Fargate for a service that runs all year.
