#!/bin/bash
# AlphaForge Frontend — deploy via direct file sync (rsync over SSH)
# Usage: ./scripts/deploy_frontend.sh [env-file]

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
echo "  Deploying Frontend → ${DEPLOY_USER}@${DEPLOY_HOST}"
echo "═══════════════════════════════════════"

echo "[1/4] Syncing files to server..."
rsync -avz --delete \
    -e "ssh $SSH_OPTS" \
    --exclude 'node_modules' --exclude 'dist' \
    --exclude '__pycache__' --exclude '*.pyc' \
    frontend/vue/ ${DEPLOY_USER}@${DEPLOY_HOST}:${DEPLOY_PATH}/frontend/vue/

echo "[2/4] Installing npm dependencies and building..."
ssh $SSH_OPTS ${DEPLOY_USER}@${DEPLOY_HOST} bash -s <<< "
set -e
cd \"$DEPLOY_PATH/frontend/vue\"

echo '  Installing npm dependencies...'
npm install --ignore-scripts

echo '  Building frontend...'
npx vite build --mode production

echo '  Reloading nginx...'
sudo nginx -t && sudo nginx -s reload 2>/dev/null || sudo systemctl reload nginx 2>/dev/null || true
sleep 2

echo '  Health check...'
for i in \$(seq 1 10); do
    if curl -sf http://localhost:80/health > /dev/null; then
        echo '✅ Frontend deployed successfully'
        exit 0
    fi
    sleep 2
done

echo '❌ Health check failed'
echo '--- nginx config test ---'
sudo nginx -t 2>&1 || true
exit 1
"
