#!/bin/bash
# Kill existing backend and restart with production env vars.
# Called by deploy scripts or run manually via SSH.

set -e

cd /home/ubuntu/AlphaForge

# ── Kill existing backend ──
OLD_PID=$(pgrep -f "uvicorn backend.dashboard.app" 2>/dev/null || true)
if [ -n "$OLD_PID" ]; then
    echo "Stopping backend (PID $OLD_PID)..."
    kill "$OLD_PID" 2>/dev/null || true
    sleep 3
fi

# Double-check
REMAINING=$(pgrep -f "uvicorn backend.dashboard.app" 2>/dev/null || true)
if [ -n "$REMAINING" ]; then
    echo "Force killing remaining processes..."
    pkill -9 -f "uvicorn backend.dashboard.app" 2>/dev/null || true
    sleep 2
fi

# ── Start new backend ──
export DATABASE_URL=postgresql://alphaforge:alphaforge@localhost:5432/alphaforge
export QMT_URL=http://47.108.150.173:9000
export QMT_TERMINAL_URL=http://47.108.150.173:9000
export DASHBOARD_HOST=127.0.0.1
export DASHBOARD_PORT=8200
export PYTHONPATH=/home/ubuntu/AlphaForge
export ALPHAFORGE_ADMIN_USER=admin
export ALPHAFORGE_ADMIN_PASSWORD=CHANGE_ME_TO_SECURE_PASSWORD

echo "Starting backend..."
nohup venv-backend/bin/python3 -m uvicorn backend.dashboard.app:app \
    --host 127.0.0.1 --port 8200 \
    >> /home/ubuntu/AlphaForge/backend.log 2>&1 &
disown

sleep 4

# Verify
if pgrep -f "uvicorn backend.dashboard.app" > /dev/null 2>&1; then
    echo BACKEND_RESTARTED
else
    echo BACKEND_FAILED
fi
