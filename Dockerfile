# AlphaForge Backend — Production Docker Image
FROM python:3.11-slim AS builder

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev && \
    rm -rf /var/lib/apt/lists/*

# Copy and install Python dependencies
COPY pyproject.toml .
RUN pip install --no-cache-dir --prefix=/install -e .

# ── Runtime image ──
FROM python:3.11-slim

WORKDIR /app

# Copy installed packages
COPY --from=builder /install /usr/local

# Copy application code
COPY backend/ backend/
COPY scripts/ scripts/

# Create runtime directories
RUN mkdir -p backend/data/runtime/{logs,models,strategies,live,metadata,paper}

# Non-root user for security
RUN useradd -m -r appuser && \
    chown -R appuser:appuser /app
USER appuser

# Health check (Python-based — curl is not available in slim image)
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8200/health')" || exit 1

EXPOSE 8200

# Run with uvicorn
CMD uvicorn backend.dashboard.app:app --host 0.0.0.0 --port 8200 --workers 2
