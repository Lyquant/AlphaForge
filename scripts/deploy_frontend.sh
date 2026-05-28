#!/bin/bash
# Deploy AlphaForge frontend to remote server
# Usage: bash scripts/deploy_frontend.sh
#
# What it does:
#   1. Install frontend dependencies (if needed)
#   2. Build production bundle (vite build)
#   3. Upload dist/ to remote
#   4. Restart backend to pick up new assets
#   5. Health check

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

# ── Config ──────────────────────────────────────────────────────────────────
REMOTE_USER="${AF_REMOTE_USER:-ubuntu}"
REMOTE_HOST="${AF_REMOTE_HOST:-162.14.115.79}"
REMOTE_PASS="${AF_REMOTE_PASS:-1+1=2alphaforge}"
REMOTE_BASE="/home/ubuntu/AlphaForge"
FRONTEND_DIR="$PROJECT_DIR/frontend/vue"

echo "=== AlphaForge Frontend Deploy ==="
echo "Remote: ${REMOTE_USER}@${REMOTE_HOST}"
echo ""

# ── Step 1: Build ───────────────────────────────────────────────────────────
echo "[1/4] Building frontend..."
cd "$FRONTEND_DIR"

# Check if node_modules exist
if [ ! -d "node_modules" ]; then
    echo "      Installing dependencies..."
    npm install
fi

# Build (skip TypeScript type-checking, vite only)
npx vite build --mode production 2>&1 | tail -10

DIST_SIZE=$(du -sh dist/ | cut -f1)
echo "      Build complete: $DIST_SIZE"

# ── Step 2: Package dist ────────────────────────────────────────────────────
echo "[2/4] Packaging dist..."
TARBALL="/tmp/af_frontend_$(date +%s).tar.gz"
tar czf "$TARBALL" -C dist .
TARBALL_SIZE=$(du -h "$TARBALL" | cut -f1)
echo "      Tarball: $TARBALL_SIZE"

# ── Step 3: Upload and extract ──────────────────────────────────────────────
echo "[3/4] Uploading and deploying to remote..."
expect -c "
set timeout 120
spawn scp -o StrictHostKeyChecking=no $TARBALL ${REMOTE_USER}@${REMOTE_HOST}:/tmp/af_frontend_deploy.tar.gz
expect {
    \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
    \"yes/no\"    { send \"yes\r\"; exp_continue }
    eof
}
"

expect -c "
set timeout 60
spawn ssh -o StrictHostKeyChecking=no ${REMOTE_USER}@${REMOTE_HOST} {
cd /home/ubuntu/AlphaForge/frontend/vue &&
if [ -d dist ]; then rm -rf dist_old && cp -r dist dist_old; fi &&
rm -rf dist && mkdir -p dist && tar xzf /tmp/af_frontend_deploy.tar.gz -C dist &&
rm -f /tmp/af_frontend_deploy.tar.gz &&
echo DIST_DEPLOYED
}
expect {
    \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
    \"yes/no\"    { send \"yes\r\"; exp_continue }
    eof
}
"

rm -f "$TARBALL"

# ── Step 4: Restart backend ─────────────────────────────────────────────────
echo "[4/4] Restarting backend to pick up new assets..."
expect -c "
set timeout 60
spawn ssh -o StrictHostKeyChecking=no ${REMOTE_USER}@${REMOTE_HOST} {
bash /home/ubuntu/AlphaForge/scripts/restart_backend.sh
}
expect {
    \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
    \"yes/no\"    { send \"yes\r\"; exp_continue }
    eof
}
"

# ── Health check ────────────────────────────────────────────────────────────
echo ""
echo "Waiting for backend to come up..."
for i in $(seq 1 15); do
    HEALTH=$(curl -s --connect-timeout 3 "http://${REMOTE_HOST}:80/health" 2>/dev/null || echo "")
    if echo "$HEALTH" | grep -q '"ok"'; then
        echo ""
        echo "=== Frontend Deploy Complete ==="
        echo "URL:     http://${REMOTE_HOST}:80/"
        echo "Status:  $HEALTH"
        exit 0
    fi
    echo "  waiting... ($i)"
    sleep 2
done

echo "WARNING: Health check timed out. Check manually."
exit 1
