#!/bin/bash
# AlphaForge Frontend — native deploy script (run on remote server via SSH)
set -e

cd /home/ubuntu/AlphaForge

echo "[1/4] Pulling latest code..."
# Force clean working tree — always match remote main, discard any local changes
git fetch origin main
git reset --hard origin/main
# Set sparse checkout — include frontend + backend (needed for serving) + scripts
git sparse-checkout set --no-cone frontend/vue/ backend/ scripts/ pyproject.toml Makefile conftest.py .env.example

echo "[2/4] Installing npm dependencies..."
cd /home/ubuntu/AlphaForge/frontend/vue
npm install --ignore-scripts

echo "[3/4] Building frontend..."
npx vite build --mode production

echo "[4/4] Reloading nginx..."
# Reload nginx to serve new dist files
sudo nginx -t && sudo nginx -s reload 2>/dev/null || sudo systemctl reload nginx 2>/dev/null || true

sleep 2

# Health check
for i in 1 2 3 4 5 6 7 8 9 10; do
    if curl -sf http://localhost:80/health > /dev/null; then
        echo "✅ Frontend deployed successfully"
        exit 0
    fi
    sleep 2
done

echo "❌ Health check failed"
echo "--- nginx config test ---"
sudo nginx -t 2>&1 || true
exit 1
