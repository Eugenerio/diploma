# syntax=docker/dockerfile:1.7

FROM python:3.13-slim AS base

# Build tools needed for OR-Tools' wheel install on slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential \
 && rm -rf /var/lib/apt/lists/*

# uv: fast Python package manager
RUN pip install --no-cache-dir uv==0.5.*

WORKDIR /app

# Install Python deps first so layer caches across source changes
COPY pyproject.toml uv.lock ./
RUN uv pip install --system --no-cache .

# Then copy the application source
COPY . .

# Persistence directory — mount a volume here in production so the SQLite
# database survives container restarts and redeploys
RUN mkdir -p /data
ENV PERSISTENCE_DB_PATH=/data/memory.sqlite3
ENV PYTHONUNBUFFERED=1
ENV PORT=8000

EXPOSE 8000

# Production entrypoint. The compose file overrides this with --reload for
# local development.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
