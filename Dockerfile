# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.6.14 /uv /uvx /bin/

COPY pyproject.toml uv.lock README.md* ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY services ./services
COPY data/policies ./data/policies
COPY db/init ./db/init
COPY scripts ./scripts
COPY evals ./evals

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

FROM python:3.12-slim AS runtime

ARG APP_UID=1000
ARG APP_GID=1000

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME="/app/.cache/huggingface"

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    libstdc++6 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid "${APP_GID}" dessq \
    && useradd --uid "${APP_UID}" --gid "${APP_GID}" --create-home --shell /bin/bash dessq \
    && mkdir -p /app/logs /app/data/voice_recordings /app/.cache/huggingface \
    && chown -R dessq:dessq /app

COPY --from=builder --chown=dessq:dessq /app/.venv /app/.venv
COPY --from=builder --chown=dessq:dessq /app/src /app/src
COPY --from=builder --chown=dessq:dessq /app/services /app/services
COPY --from=builder --chown=dessq:dessq /app/data/policies /app/data/policies
COPY --from=builder --chown=dessq:dessq /app/db/init /app/db/init
COPY --from=builder --chown=dessq:dessq /app/scripts /app/scripts
COPY --from=builder --chown=dessq:dessq /app/evals /app/evals

USER dessq

EXPOSE 8000 8001
CMD ["sh", "-c", "exec uvicorn dessq.api.app:app --host 0.0.0.0 --port \"${PORT:-8000}\""]
