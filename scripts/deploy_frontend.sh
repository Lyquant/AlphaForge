#!/bin/bash
set -e
cd "$(dirname "$0")/.."
echo "=== Frontend Deploy ==="
if ! git diff --quiet HEAD 2>/dev/null; then echo "Commit first."; exit 1; fi
git push cnb main:deploy/frontend --force
echo "✅ Deployed. https://cnb.cool/AlphaForge2026/AlphaForge"
