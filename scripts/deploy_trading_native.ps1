# AlphaForge Trading Terminal — deploy script (run on remote Windows server via SSH)
# Called from CNB pipeline: ssh admin@trading_host "powershell -File C:\AlphaForge\scripts\deploy_trading_native.ps1"

$ErrorActionPreference = "Stop"
Set-Location "C:\AlphaForge"

Write-Host "[1/4] Pulling latest code..."
git fetch origin main
# Only checkout trading-related files
git sparse-checkout set trading/ scripts/ pyproject.toml .dockerignore .env.example
git checkout main 2>$null

Write-Host "[2/4] Updating Python dependencies..."
& "C:\ProgramData\miniconda3\python.exe" -m pip install -e . --quiet

Write-Host "[3/4] Restarting trading terminal..."
# Kill existing trading server
$proc = Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like "*server.py*" }
if ($proc) {
    Stop-Process -Id $proc.Id -Force
    Start-Sleep -Seconds 2
}

# Start new trading server in background
Start-Process -FilePath "C:\ProgramData\miniconda3\python.exe" `
    -ArgumentList "C:\AlphaForge\trading\server.py" `
    -WindowStyle Hidden `
    -RedirectStandardOutput "C:\AlphaForge\trading.log" `
    -RedirectStandardError "C:\AlphaForge\trading_err.log"

Write-Host "[4/4] Waiting for startup..."
Start-Sleep -Seconds 5

# Health check
$healthy = $false
for ($i = 0; $i -lt 10; $i++) {
    try {
        $resp = Invoke-WebRequest -Uri "http://localhost:9000/health" -TimeoutSec 3 -UseBasicParsing
        if ($resp.StatusCode -eq 200) {
            $healthy = $true
            break
        }
    } catch {}
    Start-Sleep -Seconds 3
}

if ($healthy) {
    Write-Host "✅ Trading terminal deployed successfully"
    exit 0
} else {
    Write-Host "❌ Health check failed"
    Write-Host "--- Last 20 lines of trading.log ---"
    Get-Content "C:\AlphaForge\trading.log" -Tail 20 -ErrorAction SilentlyContinue
    exit 1
}
