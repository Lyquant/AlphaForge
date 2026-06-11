#!/bin/bash
# Deploy trading terminal via CNB
# Usage: bash scripts/deploy_trading.sh
set -e
cd "$(dirname "$0")/.."
echo "=== Trading Terminal Deploy ==="
echo ""

if ! git diff --quiet HEAD 2>/dev/null; then
    echo "[WARN] Uncommitted changes. Commit first."
    exit 1
fi

# Push to deploy/trading branch to trigger trading pipeline
echo "[1/2] Pushing to deploy/trading branch..."
git push cnb main:deploy/trading --force

echo ""
echo "[2/2] Deploy triggered!"
echo "查看构建: https://cnb.cool/AlphaForge2026/AlphaForge"
