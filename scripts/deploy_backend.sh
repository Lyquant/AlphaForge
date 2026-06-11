#!/bin/bash
# Deploy backend + frontend as Docker container
# Usage: bash scripts/deploy_backend.sh
set -e
cd "$(dirname "$0")/.."

echo "=== Backend + Frontend Docker Deploy ==="
echo ""

if ! git diff --quiet HEAD 2>/dev/null; then
    echo "[WARN] Uncommitted changes. Commit first."
    exit 1
fi

echo "[1/3] Pushing to deploy/backend branch..."
git push cnb main:deploy/backend --force

echo ""
echo "[2/3] Deploy triggered on CNB!"
echo ""
echo "[3/3] Pipeline will:"
echo "  1. Build Docker image (frontend + backend)"
echo "  2. Push to CNB registry"
echo "  3. SSH to server, pull image, restart container"
echo ""
echo "查看构建: https://cnb.cool/AlphaForge2026/AlphaForge"
