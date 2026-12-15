IMAGE_NAME  := mlops-model
LAMBDA_PORT := 9000

.PHONY: help install pre-commit lint format test build run run-champion invoke train-local-champion mlflow-ui-local clean deploy destroy retrain

help:           ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

install:        ## Install dependencies via uv
	uv sync

pre-commit:     ## Run pre-commit on all files
	uv run pre-commit run --all-files

lint:           ## Lint with ruff (check style and static errors)
	uv run ruff check .
	uv run ruff format --check .

format:         ## Auto format code
	uv run ruff format .
	uv run ruff check --fix .

test:           ## Run tests with coverage
	uv run pytest tests/ -v --cov=src --cov=app --cov=cli --cov-report=term-missing --cov-report=xml --cov-fail-under=80

build:          ## Build Docker image
	docker build -t $(IMAGE_NAME):latest .

run:            ## Run container locally on port $(LAMBDA_PORT)
	docker run --rm -p $(LAMBDA_PORT):8080 $(IMAGE_NAME):latest

run-champion:   ## Run the container serving the champion promoted into ./model_store
	docker run --rm -p $(LAMBDA_PORT):8080 -v $(CURDIR)/model_store:/model_store:ro -e MODEL_STORE_URI=file:///model_store $(IMAGE_NAME):latest

invoke:         ## Invoke the handler locally (requires `make run` in another terminal)
	@curl -s -X POST \
		"http://localhost:$(LAMBDA_PORT)/2015-03-31/functions/function/invocations" \
		-H "Content-Type: application/json" \
		-d '{"body": "{\"features\": [1.0, -0.5, 2.3, 0.1]}"}' | python -m json.tool

train-local-champion: ## Train 3 candidates (MLflow in SQLite) and promote the best into ./model_store
	MLFLOW_TRACKING_URI=sqlite:///mlflow.db uv run python cli.py run-experiments --runs 3
	MLFLOW_TRACKING_URI=sqlite:///mlflow.db uv run python cli.py promote

mlflow-ui-local: ## Open the local MLflow UI (reads ./mlflow.db) on http://127.0.0.1:5000
	uv run mlflow ui --backend-store-uri sqlite:///mlflow.db

clean:          ## Remove generated artifacts
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -name "*.pyc" -delete
	rm -rf model_store mlruns mlartifacts mlflow.db
	rm -rf .venv
	docker rmi $(IMAGE_NAME):latest 2>/dev/null || true

deploy:         ## Deploy to AWS (MLflow, training, Lambda)
	./scripts/deploy.sh

destroy:        ## Destroy the deployed resources
	./scripts/destroy.sh

retrain:        ## Train new candidates, promote the best one and refresh the Lambda
	./scripts/retrain.sh
