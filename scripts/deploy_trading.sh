#!/bin/bash
# AlphaForge Trading Terminal — deploy via direct file sync (scp over SSH)
# Usage: ./scripts/deploy_trading.sh [env-file]

set -e

# ── Load config ──
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -n "$1" ] && [ -f "$1" ]; then
    set -a; source "$1"; set +a
elif [ -f "$SCRIPT_DIR/../.deploy.env" ]; then
    set -a; source "$SCRIPT_DIR/../.deploy.env"; set +a
fi

TRADING_HOST="${TRADING_HOST:?TRADING_HOST not set}"
TRADING_USER="${TRADING_USER:-Administrator}"
TRADING_PORT="${TRADING_PORT:-22}"
TRADING_PASS="${TRADING_PASS:-}"

echo "═══════════════════════════════════════"
echo "  Deploying Trading → ${TRADING_USER}@${TRADING_HOST}"
echo "═══════════════════════════════════════"

# Build SSH/SCP commands
SSH_OPTS="-o StrictHostKeyChecking=no -o Port=${TRADING_PORT}"
if [ -n "$TRADING_PASS" ]; then
    SSH="sshpass -p ${TRADING_PASS} ssh ${SSH_OPTS}"
    SCP="sshpass -p ${TRADING_PASS} scp ${SSH_OPTS}"
else
    SSH="ssh ${SSH_OPTS}"
    SCP="scp ${SSH_OPTS}"
fi

# Create temp tarball of the trading directory
TMP_TAR="/tmp/trading_deploy_$$.tar.gz"
(cd trading && tar czf "$TMP_TAR" .)

# Also SCP the auth secret for JWT validation
AUTH_SECRET_FILE="backend/data/metadata/.auth_secret"
if [ -f "$AUTH_SECRET_FILE" ]; then
    echo "[0/3] Syncing auth secret..."
    $SCP "$AUTH_SECRET_FILE" "${TRADING_USER}@${TRADING_HOST}:/tmp/.auth_secret" 2>/dev/null || true
fi
# Also create the deploy PowerShell script
cat > /tmp/deploy_trading_remote.ps1 << 'PSEOF'
Set-Location 'C:\AlphaForge'

# Sync auth secret for JWT validation
$authSecretFile = 'backend\data\metadata\.auth_secret'
if (Test-Path 'C:\tmp\.auth_secret') {
    $destDir = 'backend\data\metadata'
    if (-not (Test-Path $destDir)) { New-Item -ItemType Directory -Path $destDir -Force | Out-Null }
    Copy-Item 'C:\tmp\.auth_secret' $authSecretFile -Force
    Remove-Item 'C:\tmp\.auth_secret' -ErrorAction SilentlyContinue
}
if (Test-Path $authSecretFile) {
    $env:ALPHAFORGE_AUTH_SECRET = Get-Content $authSecretFile -Raw
    $env:TRADING_SECRET = $env:ALPHAFORGE_AUTH_SECRET
    Write-Host "Auth secret loaded for JWT validation"
}

Write-Host '[1/5] Extracting files...'
tar xzf trading_deploy.tar.gz -C trading\ 2>$null
Remove-Item trading_deploy.tar.gz -ErrorAction SilentlyContinue
Remove-Item deploy_trading_remote.ps1 -ErrorAction SilentlyContinue

Write-Host '[2/5] Updating dependencies (background)...'
# Run pip install as a separate process so SSH session doesn't hang
$pipProc = Start-Process -FilePath 'C:\ProgramData\miniconda3\python.exe' `
    -ArgumentList '-m', 'pip', 'install', '-e', '.', '--quiet', '--no-warn-script-location' `
    -NoNewWindow -Wait -PassThru -RedirectStandardOutput 'C:\AlphaForge\pip_install.log' `
    -RedirectStandardError 'C:\AlphaForge\pip_install_err.log'
if ($pipProc.ExitCode -ne 0) {
    Write-Host '  pip install failed, but continuing (editable install may already be linked)'
}

Write-Host '[3/5] Stopping old trading terminal...'
$procs = Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*server.py*' }
if ($procs) {
    $procs | ForEach-Object { Stop-Process -Id $_.Id -Force }
    Start-Sleep -Seconds 2
}

Write-Host '[4/5] Starting trading terminal...'
Start-Process -FilePath 'C:\ProgramData\miniconda3\python.exe' `
    -ArgumentList 'C:\AlphaForge\trading\server.py' `
    -WindowStyle Hidden `
    -RedirectStandardOutput 'C:\AlphaForge\trading.log' `
    -RedirectStandardError 'C:\AlphaForge\trading_err.log'

Write-Host '[5/5] Waiting for startup...'
Start-Sleep -Seconds 5

$healthy = $false
for ($i = 0; $i -lt 10; $i++) {
    try {
        $resp = Invoke-WebRequest -Uri 'http://localhost:9000/health' -TimeoutSec 3 -UseBasicParsing
        if ($resp.StatusCode -eq 200) { $healthy = $true; break }
    } catch {}
    Start-Sleep -Seconds 3
}

if ($healthy) {
    Write-Host 'Trading terminal deployed successfully'
    exit 0
} else {
    Write-Host 'Health check failed'
    Get-Content 'C:\AlphaForge\trading.log' -Tail 20 -ErrorAction SilentlyContinue
    Get-Content 'C:\AlphaForge\pip_install_err.log' -Tail 10 -ErrorAction SilentlyContinue
    exit 1
}
PSEOF

echo "[1/3] Uploading files to remote..."
$SCP "$TMP_TAR" "${TRADING_USER}@${TRADING_HOST}:/AlphaForge/trading_deploy.tar.gz"
$SCP pyproject.toml "${TRADING_USER}@${TRADING_HOST}:/AlphaForge/pyproject.toml" 2>/dev/null || true
$SCP /tmp/deploy_trading_remote.ps1 "${TRADING_USER}@${TRADING_HOST}:/AlphaForge/deploy_trading_remote.ps1"
rm -f "$TMP_TAR" /tmp/deploy_trading_remote.ps1

echo "[2/3] Deploying on remote..."
$SSH "${TRADING_USER}@${TRADING_HOST}" "powershell -ExecutionPolicy Bypass -File C:\\AlphaForge\\deploy_trading_remote.ps1"
