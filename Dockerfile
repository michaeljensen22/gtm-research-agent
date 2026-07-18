# FastAPI + SQLite GTM Research Agent
# Requires Python 3.14 (see pyproject.toml). Build: docker build -t gtm-research-agent .
FROM python:3.14-slim-bookworm

WORKDIR /app

# System deps for common wheels; curl for HEALTHCHECK
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install uv (fast, lockfile-aware installs)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    # Persist SQLite on a mounted volume in production (Fly/Railway/Render/VPS)
    DATABASE_PATH=/data/gtm_research.db \
    PORT=8000

# Dependency layer (cached until lockfile changes)
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY db ./db
COPY config ./config

# Install deps only; run from /app/src so db/schema.sql resolves via repo layout
RUN uv sync --frozen --no-dev --no-install-project \
    && mkdir -p /data \
    && useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app /data

ENV PYTHONPATH=/app/src

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT}/health" || exit 1

# Host platforms inject PORT; bind all interfaces for containers/proxies
CMD ["sh", "-c", "exec uv run --no-sync uvicorn gtm_research_agent.main:app --host 0.0.0.0 --port ${PORT:-8000}"]