#!/bin/bash
# Deploy backend via CNB (native)
set -e
cd "$(dirname "$0")/.."
echo "=== Backend Deploy ==="
if ! git diff --quiet HEAD 2>/dev/null; then echo "Commit first."; exit 1; fi
git push cnb main:deploy/backend --force
echo "✅ Triggered. https://cnb.cool/AlphaForge2026/AlphaForge"
