# AlphaForge — Full Stack Docker Image (Backend + Frontend)
# Build: docker build -t alphaforge .
# Run:   docker run -d -p 80:80 -p 8200:8200 alphaforge

# ── Stage 1: Build Frontend ──
FROM node:20-alpine AS frontend-builder
WORKDIR /app
COPY frontend/vue/package.json frontend/vue/package-lock.json* ./
RUN npm ci --ignore-scripts 2>/dev/null || npm ci || true
COPY frontend/vue/ .
RUN npx vite build --mode production

# ── Stage 2: Build Backend ──
FROM python:3.11-slim AS backend-builder
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev && \
    rm -rf /var/lib/apt/lists/*
COPY pyproject.toml .
RUN pip install --no-cache-dir --prefix=/install -e .

# ── Stage 3: Runtime ──
FROM python:3.11-slim

WORKDIR /app

# System deps + nginx for frontend reverse proxy
RUN apt-get update && apt-get install -y --no-install-recommends \
    nginx supervisor curl && \
    rm -rf /var/lib/apt/lists/*

# Python packages
COPY --from=backend-builder /install /usr/local

# Backend code
COPY backend/ backend/
COPY scripts/ scripts/
COPY Makefile .

# Frontend dist
COPY --from=frontend-builder /app/dist /app/frontend/vue/dist

# Nginx config — reverse proxy /api/* to backend:8200, serve frontend static
RUN cat > /etc/nginx/sites-available/default <<'NGINX'
server {
    listen 80;
    server_name _;

    # Frontend static
    location / {
        root /app/frontend/vue/dist;
        try_files $uri $uri/ /index.html;
    }

    # API reverse proxy
    location /api/ {
        proxy_pass http://127.0.0.1:8200;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }

    # Health check
    location /health {
        proxy_pass http://127.0.0.1:8200;
    }
}
NGINX

# Supervisor — runs both backend and nginx
RUN cat > /etc/supervisor/conf.d/alphaforge.conf <<'SUPERVISOR'
[program:backend]
command=python -m uvicorn backend.dashboard.app:app --host 127.0.0.1 --port 8200 --workers 2
directory=/app
autostart=true
autorestart=true
stderr_logfile=/var/log/backend.err.log
stdout_logfile=/var/log/backend.out.log

[program:nginx]
command=nginx -g "daemon off;"
autostart=true
autorestart=true
stderr_logfile=/var/log/nginx.err.log
stdout_logfile=/var/log/nginx.out.log
SUPERVISOR

RUN mkdir -p /app/backend/data/runtime/{logs,models,strategies,live,metadata,paper}

# Non-root user
RUN useradd -m -r appuser && \
    chown -R appuser:appuser /app /var/log
USER appuser

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -sf http://localhost:80/health || exit 1

EXPOSE 80

CMD ["supervisord", "-n", "-c", "/etc/supervisor/supervisord.conf"]
