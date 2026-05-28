#!/bin/bash
# Deploy AlphaForge backend code to remote server
# Usage: bash scripts/deploy_backend.sh [branch]
#
# What it does:
#   1. Package backend/ and config files
#   2. Upload via SCP to remote
#   3. Extract on remote, backup old code
#   4. Restart backend (uvicorn)
#   5. Health check

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

# ── Config ──────────────────────────────────────────────────────────────────
REMOTE_USER="${AF_REMOTE_USER:-ubuntu}"
REMOTE_HOST="${AF_REMOTE_HOST:-162.14.115.79}"
REMOTE_PASS="${AF_REMOTE_PASS:-1+1=2alphaforge}"
REMOTE_BASE="/home/ubuntu/AlphaForge"
BRANCH="${1:-main}"

echo "=== AlphaForge Backend Deploy ==="
echo "Remote: ${REMOTE_USER}@${REMOTE_HOST}"
echo "Branch: ${BRANCH}"
echo ""

# ── Step 1: Package ─────────────────────────────────────────────────────────
echo "[1/5] Packaging backend code..."
TARBALL="/tmp/af_backend_$(date +%s).tar.gz"

tar czf "$TARBALL" -C "$PROJECT_DIR" \
  --exclude='__pycache__' \
  --exclude='.ruff_cache' \
  --exclude='.mypy_cache' \
  --exclude='.pytest_cache' \
  --exclude='node_modules' \
  --exclude='.git' \
  --exclude='frontend/' \
  --exclude='trading/' \
  --exclude='worker/' \
  --exclude='docs/' \
  --exclude='.venvs/' \
  backend/ \
  scripts/restart_backend.sh \
  Makefile \
  pyproject.toml

TARBALL_SIZE=$(du -h "$TARBALL" | cut -f1)
echo "      Created tarball: $TARBALL_SIZE"

# ── Step 2: Upload ──────────────────────────────────────────────────────────
echo "[2/5] Uploading to ${REMOTE_HOST}..."
if [ -n "$REMOTE_PASS" ]; then
expect -c "
set timeout 120
spawn scp -o StrictHostKeyChecking=no $TARBALL ${REMOTE_USER}@${REMOTE_HOST}:/tmp/af_backend_deploy.tar.gz
expect {
    \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
    \"yes/no\"    { send \"yes\r\"; exp_continue }
    eof
}
"
else
    scp -o StrictHostKeyChecking=no "$TARBALL" "${REMOTE_USER}@${REMOTE_HOST}:/tmp/af_backend_deploy.tar.gz"
fi

# ── Step 3: Extract on remote ───────────────────────────────────────────────
echo "[3/5] Extracting and backing up old code..."
expect -c "
set timeout 60
spawn ssh -o StrictHostKeyChecking=no ${REMOTE_USER}@${REMOTE_HOST} {
cd $REMOTE_BASE &&
if [ -d backend ]; then rm -rf backend_old && mv backend backend_old; fi &&
tar xzf /tmp/af_backend_deploy.tar.gz &&
rm -f /tmp/af_backend_deploy.tar.gz &&
echo EXTRACTED
}
expect {
    \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
    \"yes/no\"    { send \"yes\r\"; exp_continue }
    eof
}
"

# ── Step 4: Restart backend ─────────────────────────────────────────────────
echo "[4/5] Restarting backend..."
expect -c "
set timeout 60
spawn ssh -o StrictHostKeyChecking=no ${REMOTE_USER}@${REMOTE_HOST} {
bash $REMOTE_BASE/scripts/restart_backend.sh
}
expect {
    \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
    \"yes/no\"    { send \"yes\r\"; exp_continue }
    eof
}
"

# ── Step 5: Health check ────────────────────────────────────────────────────
echo ""
echo "[5/5] Waiting for backend to come up..."
for i in $(seq 1 15); do
    HEALTH=$(curl -s --connect-timeout 3 "http://${REMOTE_HOST}:80/health" 2>/dev/null || echo "")
    if echo "$HEALTH" | grep -q '"ok"'; then
        echo ""
        echo "=== Deploy Complete ==="
        echo "Backend: http://${REMOTE_HOST}:80/health"
        echo "Status:  $HEALTH"
        echo ""
        echo "Logs:    ssh ${REMOTE_USER}@${REMOTE_HOST} 'tail -f ${REMOTE_BASE}/backend.log'"
        rm -f "$TARBALL"
        exit 0
    fi
    echo "  waiting... ($i)"
    sleep 2
done

echo "WARNING: Health check timed out. Check manually:"
echo "  ssh ${REMOTE_USER}@${REMOTE_HOST} 'tail -f ${REMOTE_BASE}/backend.log'"
rm -f "$TARBALL"
exit 1
