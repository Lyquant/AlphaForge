# AlphaForge — Backend Only Docker Image
# Build: docker build -t alphaforge .
# Run:   docker run -d -p 8200:8200 alphaforge

FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev curl && \
    rm -rf /var/lib/apt/lists/*

COPY pyproject.toml .
RUN pip install --no-cache-dir -e .

COPY backend/ backend/
COPY scripts/ scripts/
COPY Makefile conftest.py .

RUN mkdir -p /app/backend/data/runtime/{logs,models,strategies,live,metadata,paper}

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -sf http://localhost:8200/health || exit 1

EXPOSE 8200

CMD ["python", "-m", "uvicorn", "backend.dashboard.app:app", "--host", "0.0.0.0", "--port", "8200", "--workers", "2"]
