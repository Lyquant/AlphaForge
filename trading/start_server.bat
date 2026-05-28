@echo off
REM AlphaForge QMT Server watchdog - restarts server if it exits
REM Run this once (e.g., via Scheduled Task ONSTART) and it will keep QMT running

set PYTHONPATH=C:\AlphaForge
set BACKEND_URL=http://162.14.115.79

:loop
echo [%DATE% %TIME%] Starting QMT server...
C:\ProgramData\miniconda3\python.exe -u -m trading.server >> C:\AlphaForge\qmt_watchdog.log 2>&1
echo [%DATE% %TIME%] QMT server exited (code %ERRORLEVEL%), restarting in 5 seconds...
timeout /t 5 /nobreak >nul
goto loop
