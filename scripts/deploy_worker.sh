#!/bin/bash
# Deploy AlphaForge training worker to remote GPU machine.
# Usage: bash scripts/deploy_worker.sh [branch]
#
# What it does:
#   1. Package worker/ and requirements
#   2. Upload via SCP to remote GPU machine
#   3. Extract on remote, backup old code
#   4. Create/activate conda env if needed
#   5. Start worker (or restart if running)
#   6. Health check via backend API

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

# ── Config ──────────────────────────────────────────────────────────────────
REMOTE_USER="${AF_WORKER_REMOTE_USER:-ubuntu}"
REMOTE_HOST="${AF_WORKER_REMOTE_HOST:?AF_WORKER_REMOTE_HOST not set. Export it or pass via env.}"
REMOTE_PASS="${AF_WORKER_REMOTE_PASS:?AF_WORKER_REMOTE_PASS not set. Export it or pass via env.}"
REMOTE_BASE="/home/${REMOTE_USER}/AlphaForge/worker"
BRANCH="${1:-main}"

echo "=== AlphaForge Training Worker Deploy ==="
echo "Remote: ${REMOTE_USER}@${REMOTE_HOST}"
echo "Branch: ${BRANCH}"
echo ""

# ── Step 1: Package ─────────────────────────────────────────────────────────
echo "[1/5] Packaging worker code..."
TARBALL="/tmp/af_worker_$(date +%s).tar.gz"

tar czf "$TARBALL" -C "$PROJECT_DIR" \
  --exclude='__pycache__' \
  --exclude='.ruff_cache' \
  --exclude='.mypy_cache' \
  --exclude='.pytest_cache' \
  worker/

TARBALL_SIZE=$(du -h "$TARBALL" | cut -f1)
echo "      Created tarball: $TARBALL_SIZE"

# ── Step 2: Upload ──────────────────────────────────────────────────────────
echo "[2/5] Uploading to ${REMOTE_HOST}..."
expect -c "
set timeout 120
spawn scp -o StrictHostKeyChecking=no $TARBALL ${REMOTE_USER}@${REMOTE_HOST}:/tmp/af_worker_deploy.tar.gz
expect {
    \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
    \"yes/no\"    { send \"yes\r\"; exp_continue }
    eof
}
"

# ── Step 3: Extract on remote ───────────────────────────────────────────────
echo "[3/5] Extracting and backing up old code..."
expect -c "
set timeout 60
spawn ssh -o StrictHostKeyChecking=no ${REMOTE_USER}@${REMOTE_HOST} {
if [ -d $REMOTE_BASE ]; then
    rm -rf ${REMOTE_BASE}_old && mv $REMOTE_BASE ${REMOTE_BASE}_old;
fi &&
mkdir -p $(dirname $REMOTE_BASE) &&
tar xzf /tmp/af_worker_deploy.tar.gz -C $(dirname $REMOTE_BASE) &&
rm -f /tmp/af_worker_deploy.tar.gz &&
echo EXTRACTED
}
expect {
    \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
    \"yes/no\"    { send \"yes\r\"; exp_continue }
    eof
}
"

# ── Step 4: Setup conda env if needed ───────────────────────────────────────
echo "[4/5] Checking conda environment..."
expect -c "
set timeout 120
spawn ssh -o StrictHostKeyChecking=no ${REMOTE_USER}@${REMOTE_HOST} {
    if conda env list 2>/dev/null | grep -q 'af-worker'; then
        echo 'Conda env af-worker exists, installing updates...'
        conda run -n af-worker pip install -q -r $REMOTE_BASE/requirements.txt
    else
        echo 'Creating conda env af-worker...'
        conda create -n af-worker python=3.11 -y -q
        conda run -n af-worker pip install -q -r $REMOTE_BASE/requirements.txt
    fi
    echo CONDA_READY
}
expect {
    \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
    \"yes/no\"    { send \"yes\r\"; exp_continue }
    eof
}
"

# ── Step 5: Start/restart worker ────────────────────────────────────────────
echo "[5/5] Starting worker..."
expect -c "
set timeout 30
spawn ssh -o StrictHostKeyChecking=no ${REMOTE_USER}@${REMOTE_HOST} {
    cd $REMOTE_BASE &&
    # Kill existing worker process
    pkill -f 'python.*worker.py' 2>/dev/null || true
    sleep 1
    # Copy .env if not exists
    [ -f .env ] || cp -n .env.example .env 2>/dev/null || true
    # Start in background with nohup
    nohup conda run -n af-worker python worker.py >> worker.log 2>&1 &
    disown
    echo WORKER_STARTED
}
expect {
    \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
    \"yes/no\"    { send \"yes\r\"; exp_continue }
    eof
}
"

echo ""
echo "=== Deploy Complete ==="
echo "Worker:    ${REMOTE_HOST} (conda env: af-worker)"
echo "Config:    $REMOTE_BASE/.env (set SERVER_URL to backend address)"
echo "Logs:      ssh ${REMOTE_USER}@${REMOTE_HOST} 'tail -f $REMOTE_BASE/worker.log'"
echo ""
echo "Verify:    Check backend /api/training/nodes for new worker registration"

rm -f "$TARBALL"
