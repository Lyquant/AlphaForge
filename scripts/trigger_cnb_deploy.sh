#!/bin/bash
# CNB 部署触发脚本
# 用法: bash scripts/trigger_cnb_deploy.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_DIR"

echo "=== CNB Deploy Trigger ==="
echo ""

# 1. 检查 .cnb.yml 中 imports 是否已启用
if grep -q '^imports:' .cnb.yml; then
    echo "[OK] CNB secrets imports enabled"
else
    echo "[WARN] imports not enabled in .cnb.yml"
    echo "      Make sure you created the secret repository first"
    echo ""
fi

# 2. Git commit and push
echo "[1/3] Checking git status..."
if git diff --quiet .cnb.yml 2>/dev/null; then
    echo "      .cnb.yml is up to date"
else
    echo "      Changes detected, committing..."
    git add .cnb.yml
    git commit -m "ci: trigger CNB deploy"
fi

echo "[2/3] Pushing to CNB main branch..."
git push cnb main

echo ""
echo "[3/3] Deploy triggered!"
echo ""
echo "查看构建状态: https://cnb.cool/AlphaForge2026/AlphaForge"
echo ""
echo "流水线阶段: lint → test → frontend → docker → deploy"
