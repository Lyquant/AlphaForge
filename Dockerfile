# syntax=docker/dockerfile:1.7
# ── Stage 1: builder — install Python deps into a throwaway layer ──
FROM python:3.11-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

RUN pip install \
    'fastapi>=0.110,<1.0' \
    'uvicorn[standard]>=0.24,<1.0' \
    'pydantic>=2.0,<3.0' \
    'python-dotenv>=1.0,<2.0'

# ── Stage 2: runtime — minimal image, no pip cache, non-root user ──
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    COMPUTE_ENABLED=false \
    DASHBOARD_HOST=0.0.0.0 \
    DASHBOARD_PORT=8200 \
    PYTHONPATH=/app

# Runtime only needs curl for healthcheck; everything else (gcc, pip cache,
# /var/lib/apt) is dropped here.
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 1000 alphaforge \
 && useradd  --system --uid 1000 --gid alphaforge --create-home --shell /sbin/nologin alphaforge

WORKDIR /app

# Copy pre-built deps from the builder so we don't need pip in the runtime image.
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Project source.
COPY --chown=alphaforge:alphaforge backend/ ./backend/

# Built frontend (optional — SPA fallback also works without it).
COPY --chown=alphaforge:alphaforge frontend/vue/dist ./frontend/vue/dist

# Persistent data volume.
RUN mkdir -p /app/data && chown -R alphaforge:alphaforge /app
VOLUME ["/app/data"]
USER alphaforge

EXPOSE 8200

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://localhost:8200/health/live || exit 1

# Single worker: SQLite + the in-process compute state machine don't
# tolerate concurrency. Run one replica per host behind a load balancer
# and scale by adding replicas, not workers.
CMD ["uvicorn", "backend.dashboard.app:app", "--host", "0.0.0.0", "--port", "8200", "--workers", "1"]
