#!/bin/bash
# Deploy trading terminal via CNB
# Usage: bash scripts/deploy_trading.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_DIR"

echo "=== Trading Terminal Deploy ==="
echo ""

# 1. Check if there are trading/ changes
if git diff --quiet HEAD -- trading/ 2>/dev/null; then
    echo "[OK] Trading code is up to date, no local changes"
else
    echo "[WARN] Uncommitted trading/ changes detected"
    echo "      Commit them first: git add trading/ && git commit -m 'chore: update trading'"
    exit 1
fi

# 2. Create deployment marker
echo "[1/3] Creating deploy trigger..."
DEPLOY_TIME=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
echo "# Trading Deploy - ${DEPLOY_TIME}" > trading/.deploy_trigger

# 3. Push to trigger CNB pipeline
echo "[2/3] Pushing to CNB..."
git add trading/.deploy_trigger
git commit -m "ci: deploy trading terminal - ${DEPLOY_TIME}"
git push cnb main

# 4. Cleanup marker on next commit
echo ""
echo "[3/3] Deploy triggered!"
echo ""
echo "查看构建状态: https://cnb.cool/AlphaForge2026/AlphaForge"
