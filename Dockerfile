FROM ghcr.io/astral-sh/uv:0.12.23 AS uv

# Official AWS base image for Lambda with Python 3.13
FROM public.ecr.aws/lambda/python:3.13

# uv, used only at build time to install the locked dependencies
COPY --from=uv /uv /bin/uv

WORKDIR ${LAMBDA_TASK_ROOT}

# Dependencies (separate layer for efficient caching).
# Installs only production dependencies, exactly as pinned in uv.lock.
COPY pyproject.toml uv.lock ./
RUN uv export --frozen --no-dev --no-hashes --no-emit-project -o requirements.txt \
    && uv pip install --system --no-cache -r requirements.txt \
    && rm requirements.txt

# Application code: the handler stays at the task root, the model package under src/
COPY app/app.py ./
COPY src/ ./src/

# The function loads the champion model from a model store, set by MODEL_STORE_URI.
# By default the store is a folder inside the image, with a placeholder model trained at
# build time with the same libraries used at runtime (INCLUDE_PLACEHOLDER_MODEL=true). Local
# runs and CI use it, so the container works without AWS.
# The AWS deploy sets INCLUDE_PLACEHOLDER_MODEL=false, so the image holds no model at all, and
# sets MODEL_STORE_URI=s3://<bucket> on the function: it then loads the champion from S3.
ARG INCLUDE_PLACEHOLDER_MODEL=true
ENV MODEL_STORE_URI=file://${LAMBDA_TASK_ROOT}/model_store
RUN if [ "$INCLUDE_PLACEHOLDER_MODEL" = "true" ]; then \
        python -m src.model.placeholder; \
    fi

# Handler: file.function
CMD ["app.handler"]