"""Cloud-mode Docker image for AlphaForge.

The image does NOT install pyqlib. Compute is gated off via COMPUTE_ENABLED=false,
and the Qlib binary store is never read at runtime — only the metadata store
(SQLite) and the REST API surface area are required.

For local-mode development with Qlib, run `make dev-backend` instead.
"""

# syntax=docker/dockerfile:1.7
FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# System deps: only what FastAPI + SQLite need. No compilers, no numpy.
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/*

# Python deps for cloud mode. Pinning minor versions so the lockfile is reproducible.
RUN pip install \
    'fastapi>=0.110,<1.0' \
    'uvicorn[standard]>=0.24,<1.0' \
    'pydantic>=2.0,<3.0' \
    'python-dotenv>=1.0,<2.0'

# Project metadata (no editable install — we only import the package).
COPY pyproject.toml ./
COPY backend/ ./backend/

# Frontend build (optional; the SPA fallback also works without it).
COPY frontend/vue/dist ./frontend/vue/dist

# Persistent data — mounted at runtime.
RUN mkdir -p /app/data
VOLUME ["/app/data"]

# Cloud mode is the default for the image; operators can override at run-time.
ENV COMPUTE_ENABLED=false \
    DASHBOARD_HOST=0.0.0.0 \
    DASHBOARD_PORT=8200 \
    PYTHONPATH=/app

EXPOSE 8200

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://localhost:8200/health || exit 1

CMD ["uvicorn", "backend.dashboard.app:app", "--host", "0.0.0.0", "--port", "8200", "--workers", "1"]
