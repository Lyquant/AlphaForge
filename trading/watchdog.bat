@echo off
cd /d C:\AlphaForge
set PYTHONPATH=C:\AlphaForge

echo [Watchdog] AlphaForge Trading Terminal Watchdog
echo [Watchdog] Started at %DATE% %TIME%
echo [Watchdog] Will auto-restart on crash

:restart
echo [Watchdog] Starting trading server...
echo [Watchdog] %DATE% %TIME% >> C:\AlphaForge\watchdog.log

C:\ProgramData\miniconda3\python.exe -u -m trading.server

echo [Watchdog] Server exited with code %errorlevel%
echo [Watchdog] Server exited at %DATE% %TIME% >> C:\AlphaForge\watchdog.log
echo [Watchdog] Restarting in 5 seconds...

echo [Watchdog] Checking if server is healthy...
timeout /t 5 /nobreak >nul

:: Simple health check before restarting
powershell -Command "try { $r = curl http://localhost:9000/health -TimeoutSec 5; if ($r.StatusCode -eq 200) { 'OK' } else { 'DOWN' } } catch { 'DOWN' }" >nul

goto restart
