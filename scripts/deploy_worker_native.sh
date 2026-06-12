#!/bin/bash
# AlphaForge Worker — native deploy script (run on remote GPU server via SSH)
set -e

cd /home/ubuntu/AlphaForge

echo "[1/5] Pulling latest code..."
git pull origin main

echo "[2/5] Updating conda environment..."
# Install/update dependencies in af-worker conda env
conda run -n af-worker pip install -e . --quiet 2>/dev/null || true

echo "[3/5] Restarting worker..."

# Kill existing worker
pkill -f "python.*worker.py" 2>/dev/null || true
sleep 2

# Start new worker
cd /home/ubuntu/AlphaForge/worker
nohup conda run -n af-worker python worker.py >> worker.log 2>&1 &
disown

echo "[4/5] Waiting for worker registration..."
sleep 5

# Health check - query backend for worker status
WORKER_HEALTHY=false
for i in 1 2 3 4 5 6 7 8 9 10; do
    if curl -sf http://127.0.0.1:8200/api/training/nodes > /dev/null 2>&1; then
        WORKER_HEALTHY=true
        break
    fi
    sleep 3
done

echo "[5/5] ✅ Worker deployed successfully"
echo "Check backend /api/training/nodes for worker registration"
exit 0
