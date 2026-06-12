# AlphaForge — Full Stack Docker Image (Backend + Frontend)
# Build: docker build -t alphaforge .
# Run:   docker run -d -p 80:80 -p 8200:8200 alphaforge

# ── Stage 1: Build Frontend ──
FROM node:20-alpine AS frontend-builder
WORKDIR /app
COPY frontend/vue/package.json frontend/vue/package-lock.json* ./
RUN npm ci --ignore-scripts || npm install
COPY frontend/vue/ .
# Build with debug on failure
RUN npx vite build --mode production || (echo "=== BUILD FAILED ===" && ls -la src/ && cat vite.config.ts 2>/dev/null || echo "no vite config" && exit 1)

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

RUN apt-get update && apt-get install -y --no-install-recommends \
    nginx supervisor curl && \
    rm -rf /var/lib/apt/lists/*

COPY --from=backend-builder /install /usr/local

COPY backend/ backend/
COPY scripts/ scripts/
COPY Makefile conftest.py .

COPY --from=frontend-builder /app/dist /app/frontend/vue/dist

# Nginx config
RUN cat > /etc/nginx/sites-available/default <<'NGINX'
server {
    listen 80;
    server_name _;
    location / {
        root /app/frontend/vue/dist;
        try_files $uri $uri/ /index.html;
    }
    location /api/ {
        proxy_pass http://127.0.0.1:8200;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
    location /health {
        proxy_pass http://127.0.0.1:8200;
    }
}
NGINX

# Supervisor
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

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -sf http://localhost:80/health || exit 1

EXPOSE 80 8200

CMD ["supervisord", "-n", "-c", "/etc/supervisor/supervisord.conf"]
