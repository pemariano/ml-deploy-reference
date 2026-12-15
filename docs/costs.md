# Costs and capacity

What this project costs on AWS, how the bill grows with data and traffic, what an always-on alternative (ECS on Fargate) would cost, and how much load the current setup can take. For the commands that create and remove the resources, see [deploy-to-aws.md](deploy-to-aws.md).

## Before you read the numbers

- **Prices are on-demand prices for `us-east-1`, read from the AWS Price List API on 14/12/2026, without taxes.** To check a price again: `aws pricing get-products --region us-east-1 --service-code AmazonEC2 --filters ...`. Other regions cost more: in `sa-east-1` (Sao Paulo) the `t4g.small` costs US$ 0.0268/h (1.6 times) and the `db.t4g.micro` US$ 0.034/h (2.1 times).
- **A month is 730 hours.**
- **Free tier is ignored**, except in one column of the Lambda table. The [Lambda pricing page](https://aws.amazon.com/lambda/pricing/) says the free tier includes 1 million requests and 400,000 GB-seconds per month. New accounts get US$ 100 in credits, and up to US$ 100 more ([AWS Free Tier](https://aws.amazon.com/free/)).
- **The Lambda numbers assume a warm request takes 20 ms.** This is an assumption, not a measurement. Measure yours: every invocation writes a `REPORT` line with `Billed Duration` to CloudWatch Logs. The run time part of the cost scales linearly with it. For reference, the handler itself (parse the JSON, validate, predict, build the response) took 0.11 ms per request in a loop on an Apple M1, so most of a real request is the overhead around the model, not the model.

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

### What Fargate is

In AWS's words, "AWS Fargate is a technology that you can use with Amazon ECS to run containers without having to manage servers or clusters of Amazon EC2 instances" ([AWS Fargate](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/AWS_Fargate.html)). In practice:

- **ECS** (Elastic Container Service) is the orchestrator: you describe a *task* (which image, how much CPU and memory, which ports) and a *service* (how many copies of the task to keep running, and behind which load balancer).
- **Fargate** is where those tasks run: AWS provides the machine for each task, and you pay for the vCPU and memory the task asked for, per second, while it runs. There is no EC2 instance to patch or size.
- Each task is a long-running process: the same image as today, but with a web server inside (for example FastAPI with Uvicorn) instead of a Lambda handler, answering many requests one after the other.
- Task sizes go from 0.25 vCPU with 512 MiB up to 32 vCPU with 244 GB, in fixed combinations ([task CPU and memory](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-tasks-services.html)). The tasks priced below use 0.5 vCPU and 1 GB.

### Fargate or Kubernetes

**ECS on Fargate is the next step this document prices.** It runs the same container image, there are no servers or cluster to manage, and it removes the Lambda limits (maximum run time, memory, cold starts). Kubernetes (EKS) only pays off when the company already runs a cluster and the model has to live inside it: the EKS control plane alone costs US$ 0.10/h (US$ 73 per month), before any node, and it adds a lot to learn and operate.

### Are they always on

- **EKS** bills the control plane every hour it exists, plus the nodes (EC2 instances) or the Fargate pods. It is always on.
- **Fargate** bills each task per second, with a 1-minute minimum ([Fargate pricing](https://aws.amazon.com/fargate/pricing/)), for as long as it runs, whether or not it receives requests. In practice it is always on: a service that answers clients keeps at least one or two tasks running all day. Service Auto Scaling can take a service to zero tasks (minimum capacity 0), but then a request that arrives finds no task to answer it until the scaling reacts and a new task starts, and the load balancer is billed by the hour either way. That fits batch work, not an API.

### What a minimal Fargate setup costs

Two tasks in two Availability Zones (so one zone failure does not take the model down) behind an Application Load Balancer, arm64:

| Item | Price | Per month (US$) |
| --- | --- | --- |
| 2 tasks of 0.5 vCPU and 1 GB | US$ 0.03238/vCPU-h, US$ 0.00356/GB-h | 28.84 |
| Application Load Balancer, fixed hourly part | US$ 0.0225/h | 16.43 |
| ALB capacity units (1 LCU, the low traffic case) | US$ 0.008/LCU-h | 5.84 |
| Public IPv4 of the ALB (one per zone) | US$ 0.005/h each | 7.30 |
| Public IPv4 of the tasks, if they run in public subnets | US$ 0.005/h each | 7.30 |
| **Total** | | **58.40 to 65.70** |

- A single task of 0.25 vCPU and 0.5 GB, with no load balancer, costs US$ 7.21 per month, but it has no fixed address, no health checks and no redundancy. It is fine for a test, not for a client.
- Tasks in private subnets avoid their public IPs but need a NAT Gateway (US$ 0.045/h, or US$ 32.85 per month, plus US$ 0.045/GB) or VPC interface endpoints for ECR, S3 and CloudWatch (US$ 0.01 per endpoint-hour, or US$ 7.30 per month, plus US$ 0.01/GB).
- An ALB is billed by LCU, on whichever of these is highest in the hour: 25 new connections per second, 3,000 active connections per minute, 1 GB processed per hour, or 1,000 rule evaluations per second ([ELB pricing](https://aws.amazon.com/elasticloadbalancing/pricing/)). For small JSON requests, new connections usually decide: clients that reuse connections (keep-alive) keep it near 1 LCU, clients that open a connection per request use 1 LCU per 25 requests per second.

### How much load each one takes

The two scale in different ways, and that matters as much as the price.

- **Lambda** has no capacity to choose. Each request gets its own environment, and Lambda adds environments as requests arrive, up to the account concurrency quota (see [Capacity of the current setup](#capacity-of-the-current-setup)). At 20 ms per request, 1,000 requests per second need about 20 concurrent environments (requests per second x duration), far below the default quota of 1,000. A spike costs some cold starts, not errors.
- **Fargate** handles what the running tasks can handle, and you decide how many run. One task's capacity is about its vCPU divided by the CPU time of one request: a task of 0.5 vCPU that spends 20 ms of CPU per request does at most 25 requests per second. Running a task at 100% makes latency grow, so the usual practice is to scale before that; this document uses a target of 70% CPU, which gives **17.5 requests per second per task at 20 ms**. Above what the tasks can take, requests queue and time out.
- **Fargate scales, but not instantly.** Service Auto Scaling with target tracking (on average CPU or on requests per task) "scales out proportionally to the metric as fast as it can", from metrics ECS sends every minute, and then each new task has to start and pass the load balancer health check. AWS does not state how long a task takes to start. So the tasks must be sized for the expected peak plus the time it takes to react, while Lambda follows the curve of the traffic.

### Same load, same assumptions

To compare like with like, the tables use the same time per request on both sides: on Lambda as billed duration, on Fargate as CPU time of one vCPU. Fargate uses tasks of 0.5 vCPU and 1 GB at the 70% target, at least 2 tasks, the ALB and public IPs for the ALB and the tasks. The load is constant, all day. US$ per month:

**At 20 ms per request** (the assumption used in the rest of this document):

| Load (requests per second) | Lambda | Fargate tasks | Fargate, clients reuse connections | Fargate, one connection per request |
| --- | --- | --- | --- | --- |
| 10 | 12.26 | 2 | 65.70 | 65.70 |
| 50 | 61.32 | 3 | 83.77 | 89.61 |
| 100 | 122.64 | 6 | 137.97 | 155.49 |
| 500 | 613.20 | 29 | 553.52 | 664.48 |
| 1,000 | 1,226.40 | 58 | 1,077.48 | 1,305.24 |

**At 2 ms per request** (a light request, closer to what the model itself costs):

| Load (requests per second) | Lambda | Fargate tasks | Fargate, clients reuse connections | Fargate, one connection per request |
| --- | --- | --- | --- | --- |
| 10 | 5.96 | 2 | 65.70 | 65.70 |
| 50 | 29.78 | 2 | 65.70 | 71.54 |
| 100 | 59.57 | 2 | 65.70 | 83.22 |
| 500 | 297.84 | 3 | 83.77 | 194.73 |
| 1,000 | 595.68 | 6 | 137.97 | 365.73 |

What the tables show:

- **When each request needs a lot of CPU, the two cost about the same per request**, even at 1,000 requests per second: Fargate needs more tasks in proportion to the load, and Lambda bills the same time. Up to 100 requests per second Fargate costs more; from 500 it saves 10% to 12% when clients reuse connections, and still costs more when they do not.
- **When each request is light, Fargate is much cheaper at volume**: Lambda never goes below US$ 0.20 per million requests plus the billed time of each one, while one task answers hundreds of light requests per second. Fargate wins from about 110 requests per second when clients reuse connections (165 when they do not), and at 1,000 it costs 23% to 61% of the Lambda bill.
- **Real traffic is not constant.** The tables are the best case for Fargate. With peaks during the day and quiet nights, Lambda pays only for the requests, while Fargate pays for at least 2 tasks all the time plus room for the peaks. The more uneven the traffic, the later Fargate starts to pay off.
- The 20 ms and 2 ms are assumptions. A load test on each platform gives the real time per request and the real requests per task, and the comparison should be redone with them.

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

## Conclusion: current setup vs Fargate

**Today, Lambda is the right choice by a wide margin.** The model gets a few requests per deploy session and costs nothing while idle. The same model on Fargate would cost at least US$ 58 to 66 per month just to be available, 24 hours a day, for traffic that does not exist. The only fixed cost of this project is the MLflow server and its database, and that does not change with either choice.

Lambda stays cheaper while:

- the traffic is below about 110 requests per second sustained, or comes in bursts with quiet periods;
- the traffic is unpredictable: Lambda absorbs a spike up to the concurrency quota without any sizing, while Fargate only takes what the running tasks take until the scaling reacts.

Moving to Fargate pays off when one or more of these is true:

1. **High and steady volume of light requests**: from about 110 to 165 requests per second all day, with requests that need little CPU. This is where Fargate is cheaper, and the gap grows with the volume.
2. **Latency without cold starts is a requirement**, for example a client with a strict response time on every request. Lambda can do this with provisioned concurrency, which is not priced here and removes the free tier.
3. **The request does not fit Lambda**: runs longer than 30 minutes, needs more than 10 GB of memory, or a payload bigger than 6 MB.
4. **The service needs to keep state in memory** across requests (a big model that takes long to load, a connection pool, a local cache), which a long-running task keeps and short-lived Lambda environments reload at every cold start.

When each request is heavy (tens of ms of CPU or more), cost alone does not justify the move at any volume in the tables: the two cost about the same per request, and the decision comes down to items 2 to 4.

Before deciding with real money, measure: a load test on Lambda gives the billed duration per request, and the same test on one Fargate task gives how many requests per second it takes at 70% CPU. With those two numbers the tables above can be redone for the real model.
