#!/bin/bash
# Deploy frontend via CNB
# Usage: bash scripts/deploy_frontend.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_DIR"

echo "=== Frontend Deploy ==="
echo ""

if ! git diff --quiet HEAD 2>/dev/null; then
    echo "[WARN] Uncommitted changes detected"
    echo "      Commit them first: git add . && git commit -m 'chore: update'"
    exit 1
fi

echo "[1/3] Creating deploy trigger..."
DEPLOY_TIME=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
echo "# Frontend Deploy - ${DEPLOY_TIME}" > frontend/vue/.deploy_trigger

echo "[2/3] Pushing to CNB..."
git add frontend/vue/.deploy_trigger
git commit -m "ci: deploy frontend - ${DEPLOY_TIME}"
git push cnb main

echo ""
echo "[3/3] Deploy triggered!"
echo "查看构建: https://cnb.cool/AlphaForge2026/AlphaForge"
