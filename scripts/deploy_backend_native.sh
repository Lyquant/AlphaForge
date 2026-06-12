#!/bin/bash
# AlphaForge Backend — native deploy script (run on remote server via SSH)
set -e

cd /home/ubuntu/AlphaForge

echo "[1/5] Pulling latest code..."
# Clean any local modifications before pulling (prevents git merge conflicts)
git reset --hard HEAD
git checkout -- scripts/deploy_backend_native.sh scripts/deploy_frontend_native.sh 2>/dev/null || true
git fetch origin main
# Only checkout backend-related files
git sparse-checkout set backend/ scripts/ pyproject.toml Makefile conftest.py .env.example
git checkout main 2>/dev/null || true
git pull origin main 2>/dev/null || git reset --hard origin/main

echo "[2/5] Installing dependencies..."
venv-backend/bin/pip install -e . --quiet

echo "[3/5] Restarting backend..."

# Graceful shutdown: SIGTERM → wait → SIGKILL only if needed
OLD_PID=$(pgrep -f "uvicorn backend.dashboard.app" 2>/dev/null || true)
if [ -n "$OLD_PID" ]; then
    echo "  Stopping existing backend (PID $OLD_PID)..."
    kill "$OLD_PID" 2>/dev/null || true
    for i in 1 2 3 4 5; do
        sleep 1
        pgrep -f "uvicorn backend.dashboard.app" > /dev/null 2>&1 || break
    done
    if pgrep -f "uvicorn backend.dashboard.app" > /dev/null 2>&1; then
        echo "  Process did not exit, force killing..."
        pkill -9 -f "uvicorn backend.dashboard.app" 2>/dev/null || true
    fi
fi

# Start new backend
export DATABASE_URL="${DATABASE_URL:-postgresql://alphaforge:alphaforge@localhost:5432/alphaforge}"
export PYTHONPATH=/home/ubuntu/AlphaForge
export DASHBOARD_HOST=0.0.0.0
export DASHBOARD_PORT=8200

nohup venv-backend/bin/python3 -m uvicorn backend.dashboard.app:app \
    --host 0.0.0.0 --port 8200 \
    >> /home/ubuntu/AlphaForge/backend.log 2>&1 &
disown

echo "[4/5] Waiting for startup..."
sleep 4

# Health check
for i in 1 2 3 4 5 6 7 8 9 10; do
    if curl -sf http://localhost:8200/health > /dev/null; then
        echo "[5/5] ✅ Backend deployed successfully"
        exit 0
    fi
    sleep 2
done

echo "[5/5] ❌ Health check failed"
echo "--- Last 30 lines of backend.log ---"
tail -30 /home/ubuntu/AlphaForge/backend.log
exit 1
