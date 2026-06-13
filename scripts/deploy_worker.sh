#!/bin/bash
# AlphaForge Worker — deploy via direct file sync (rsync over SSH)
# Usage: ./scripts/deploy_worker.sh [env-file]

set -e

# ── Load config ──
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -n "$1" ] && [ -f "$1" ]; then
    set -a; source "$1"; set +a
elif [ -f "$SCRIPT_DIR/../.deploy.env" ]; then
    set -a; source "$SCRIPT_DIR/../.deploy.env"; set +a
fi

WORKER_HOST="${WORKER_HOST:?WORKER_HOST not set}"
WORKER_USER="${WORKER_USER:-ubuntu}"
WORKER_PATH="${WORKER_PATH:-/home/ubuntu/AlphaForge}"
WORKER_PORT="${WORKER_PORT:-22}"

SSH_OPTS="-o StrictHostKeyChecking=no -p ${WORKER_PORT}"
if [ -n "$WORKER_SSH_KEY" ]; then
    SSH_OPTS="$SSH_OPTS -i $WORKER_SSH_KEY"
fi

echo "═══════════════════════════════════════"
echo "  Deploying Worker → ${WORKER_USER}@${WORKER_HOST}"
echo "═══════════════════════════════════════"

echo "[1/4] Syncing files to server..."
rsync -avz --delete \
    -e "ssh $SSH_OPTS" \
    --exclude '__pycache__' --exclude '*.pyc' \
    --exclude 'venv-worker' \
    --exclude '.git/' \
    worker/ ${WORKER_USER}@${WORKER_HOST}:${WORKER_PATH}/worker/
rsync -avz --delete \
    -e "ssh $SSH_OPTS" \
    pyproject.toml \
    ${WORKER_USER}@${WORKER_HOST}:${WORKER_PATH}/ 2>/dev/null || true

echo "[2/4] Updating worker venv and restarting..."
ssh $SSH_OPTS ${WORKER_USER}@${WORKER_HOST} bash -s <<< "
set -e
cd \"$WORKER_PATH\"

echo '  Updating worker venv...'
[ -d venv-worker ] || python3 -m venv venv-worker
venv-worker/bin/pip install -e . --quiet 2>&1 | tail -1
cd worker
../venv-worker/bin/pip install -e . --quiet 2>&1 | tail -1

echo '  Restarting worker...'
pkill -f 'python.*worker.py' 2>/dev/null || true
sleep 2

export SERVER_URL=\"\${WORKER_SERVER_URL:-http://127.0.0.1:8200}\"
export WORKER_SECRET=\"\${WORKER_SECRET:-alphaforge2026-worker-key}\"
cd \"$WORKER_PATH/worker\"

nohup ../venv-worker/bin/python worker.py >> worker.log 2>&1 &
disown

echo '  Waiting for worker registration...'
sleep 5

echo '  Health check...'
for i in \$(seq 1 10); do
    if pgrep -f 'worker.py' > /dev/null 2>&1; then
        echo '✅ Worker deployed successfully'
        tail -5 \"$WORKER_PATH/worker/worker.log\" 2>/dev/null || true
        exit 0
    fi
    sleep 2
done

echo '❌ Worker failed to start'
tail -20 \"$WORKER_PATH/worker/worker.log\" 2>/dev/null || true
exit 1
"
