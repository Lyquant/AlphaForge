#!/bin/bash
# Deploy backend via CNB
# Usage: bash scripts/deploy_backend.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_DIR"

echo "=== Backend Deploy ==="
echo ""

# 1. Check for uncommitted changes
if ! git diff --quiet HEAD 2>/dev/null; then
    echo "[WARN] Uncommitted changes detected"
    echo "      Commit them first: git add . && git commit -m 'chore: update'"
    exit 1
fi

# 2. Create deployment marker
echo "[1/3] Creating deploy trigger..."
DEPLOY_TIME=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
echo "# Backend Deploy - ${DEPLOY_TIME}" > backend/.deploy_trigger

# 3. Push to trigger CNB pipeline
echo "[2/3] Pushing to CNB..."
git add backend/.deploy_trigger
git commit -m "ci: deploy backend - ${DEPLOY_TIME}"
git push cnb main

echo ""
echo "[3/3] Deploy triggered!"
echo "查看构建: https://cnb.cool/AlphaForge2026/AlphaForge"
