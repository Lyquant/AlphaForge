#!/bin/bash
# Deploy trading terminal code to remote Windows server
# Usage: make deploy-trading  or  bash scripts/deploy_trading.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

REMOTE_USER="${AF_TRADING_REMOTE_USER:-administrator}"
REMOTE_HOST="${AF_TRADING_REMOTE_HOST:-47.108.150.173}"
REMOTE_PASS="${AF_TRADING_REMOTE_PASS:-1+1=2Quant}"

echo "=== AlphaForge Trading Terminal Deploy ==="

# Package trading/ into tarball
echo "[1/3] Packaging trading code..."
tar czf /tmp/af_trading_update.tar.gz -C "$PROJECT_DIR" trading/

# Upload tarball
echo "[2/3] Uploading to ${REMOTE_HOST}..."
expect -c "
set timeout 60
spawn scp -o StrictHostKeyChecking=no /tmp/af_trading_update.tar.gz ${REMOTE_USER}@${REMOTE_HOST}:C:/AlphaForge/af_trading_update.tar.gz
expect \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
expect eof
"

# Run deploy script on remote
echo "[3/3] Deploying and restarting..."
expect -c "
set timeout 60
spawn ssh -o StrictHostKeyChecking=no ${REMOTE_USER}@${REMOTE_HOST} \"C:\\\\ProgramData\\\\miniconda3\\\\python.exe\" C:/AlphaForge/scripts/deploy_remote.py
expect \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
expect eof
"

rm -f /tmp/af_trading_update.tar.gz

echo "Waiting for backend..."
sleep 12

# Health check
for i in $(seq 1 8); do
    HEALTH=$(curl -s --connect-timeout 3 "http://${REMOTE_HOST}:9000/health" 2>/dev/null || echo "")
    if echo "$HEALTH" | grep -q '"ok"'; then
        echo ""
        echo "=== Deploy Complete ==="
        echo "Status: $HEALTH"

        # Sync QMT API token to backend database
        echo ""
        echo "[Sync] Fetching QMT API token..."
        TOKEN=$(expect -c "
            set timeout 10
            spawn ssh -o StrictHostKeyChecking=no ${REMOTE_USER}@${REMOTE_HOST} \"powershell -Command \\\"Get-Content C:\\AlphaForge\\trading\\.api_token -ErrorAction SilentlyContinue\\\"\"
            expect \"*assword*\" { send \"${REMOTE_PASS}\r\"; exp_continue }
            expect eof
        " 2>&1 | tail -1)
        TOKEN=$(echo "$TOKEN" | tr -d '[:space:]')
        if [ -n "$TOKEN" ] && [ ${#TOKEN} -gt 10 ]; then
            echo "[Sync] Token found (${#TOKEN} chars), syncing to backend DB..."
            expect -c "
                set timeout 15
                spawn ssh -o StrictHostKeyChecking=no ubuntu@162.14.115.79 \"psql -U alphaforge -d alphaforge -c \\\"INSERT INTO metadata (key, value) VALUES ('trading_api_token', '${TOKEN}') ON CONFLICT (key) DO UPDATE SET value = '${TOKEN}', updated_at = NOW();\\\"\"
                expect \"*assword*\" { send \"alphaforge\r\"; exp_continue }
                expect eof
            " 2>&1 | tail -5
            echo "[Sync] Done"
        else
            echo "[Sync] WARNING: No valid token found on QMT"
        fi
        exit 0
    fi
    echo "  waiting... ($i)"
    sleep 4
done

echo "WARNING: Health check timed out. Check manually."
exit 1