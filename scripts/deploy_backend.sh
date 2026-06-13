#!/bin/bash
# AlphaForge Backend — deploy via direct file sync (rsync over SSH)
# Usage: ./scripts/deploy_backend.sh [env-file]

set -e

# ── Load config ──
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -n "$1" ] && [ -f "$1" ]; then
    set -a; source "$1"; set +a
elif [ -f "$SCRIPT_DIR/../.deploy.env" ]; then
    set -a; source "$SCRIPT_DIR/../.deploy.env"; set +a
fi

DEPLOY_HOST="${DEPLOY_HOST:?DEPLOY_HOST not set}"
DEPLOY_USER="${DEPLOY_USER:-ubuntu}"
DEPLOY_PATH="${DEPLOY_PATH:-/home/ubuntu/AlphaForge}"
DEPLOY_PORT="${DEPLOY_PORT:-22}"

SSH_OPTS="-o StrictHostKeyChecking=no -p ${DEPLOY_PORT}"
if [ -n "$DEPLOY_SSH_KEY" ]; then
    SSH_OPTS="$SSH_OPTS -i $DEPLOY_SSH_KEY"
fi

echo "═══════════════════════════════════════"
echo "  Deploying Backend → ${DEPLOY_USER}@${DEPLOY_HOST}"
echo "═══════════════════════════════════════"

echo "[1/3] Syncing files to server..."
rsync -avz --delete \
    -e "ssh $SSH_OPTS" \
    --exclude '__pycache__' --exclude '*.pyc' --exclude '*.pyo' \
    --exclude 'venv-backend' --exclude 'venv-worker' \
    --exclude 'data/' --exclude '*.log' \
    --exclude '.git/' \
    backend/ ${DEPLOY_USER}@${DEPLOY_HOST}:${DEPLOY_PATH}/backend/
rsync -avz --delete \
    -e "ssh $SSH_OPTS" \
    pyproject.toml Makefile conftest.py \
    ${DEPLOY_USER}@${DEPLOY_HOST}:${DEPLOY_PATH}/ || true

echo "[2/3] Installing dependencies and restarting..."
# Build remote script with $DEPLOY_PATH substituted (escape remote-only vars)
read -r -d '' REMOTE_SCRIPT << EOF || true
set -e
DEPLOY_PATH="$DEPLOY_PATH"
cd "\$DEPLOY_PATH"

echo "  Installing dependencies..."
venv-backend/bin/pip install -e . --quiet 2>&1 | tail -1

echo "  Ensuring default admin account..."
export DATABASE_URL="\${DATABASE_URL:-postgresql://alphaforge:alphaforge@localhost:5432/alphaforge}"
export ALPHAFORGE_ADMIN_USER="admin"
export ALPHAFORGE_ADMIN_PASSWORD="admin123"
venv-backend/bin/python3 backend/scripts/setup_admin.py 2>&1 | head -3

echo "  Restarting backend..."
OLD_PID=\$(pgrep -f "uvicorn backend.dashboard.app" 2>/dev/null || true)
if [ -n "\$OLD_PID" ]; then
    echo "  Stopping backend (PID \$OLD_PID)..."
    kill "\$OLD_PID" 2>/dev/null || true
    sleep 2
    pgrep -f "uvicorn backend.dashboard.app" > /dev/null 2>&1 && pkill -9 -f "uvicorn backend.dashboard.app" 2>/dev/null || true
fi

export DATABASE_URL="\${DATABASE_URL:-postgresql://alphaforge:alphaforge@localhost:5432/alphaforge}"
export PYTHONPATH="\$DEPLOY_PATH"
export DASHBOARD_HOST=0.0.0.0
export DASHBOARD_PORT=8200
export WORKER_SECRET="\${WORKER_SECRET:-alphaforge2026-worker-key}"

nohup venv-backend/bin/python3 -m uvicorn backend.dashboard.app:app \\
    --host 0.0.0.0 --port 8200 \\
    >> "\$DEPLOY_PATH/backend.log" 2>&1 &
disown

echo "  Waiting for startup..."
sleep 4

echo "  Health check..."
for i in \$(seq 1 10); do
    if curl -sf http://localhost:8200/health > /dev/null; then
        echo "✅ Backend deployed successfully"
        exit 0
    fi
    sleep 2
done

echo "❌ Health check failed"
echo "--- Last 30 lines of backend.log ---"
tail -30 "\$DEPLOY_PATH/backend.log"
exit 1
EOF

ssh $SSH_OPTS ${DEPLOY_USER}@${DEPLOY_HOST} bash -s <<< "$REMOTE_SCRIPT"
