#!/bin/bash
# Deploy backend + frontend to the same remote Linux server.
# Usage: bash scripts/deploy_all.sh [branch]
#
# Note: This deploys backend + frontend only (they share the same server).
# Worker and trading are deployed separately via:
#   bash scripts/deploy_worker.sh [branch]    (GPU machine)
#   make deploy-trading                        (Windows machine)

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "========================================"
echo "  AlphaForge Backend + Frontend Deploy"
echo "========================================"
echo ""

bash "$SCRIPT_DIR/deploy_backend.sh" "$1"
echo ""
echo "---"
echo ""
bash "$SCRIPT_DIR/deploy_frontend.sh"
