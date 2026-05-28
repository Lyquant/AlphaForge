@echo off
REM Start training worker on Windows
REM Prerequisites:
REM   1. Copy .env.example to .env and edit SERVER_URL
REM   2. pip install -r requirements.txt

set SCRIPT_DIR=%~dp0
set PROJECT_ROOT=%SCRIPT_DIR%..

REM Load .env if present
if exist "%SCRIPT_DIR%.env" (
    for /f "tokens=1,* delims==" %%a in (%SCRIPT_DIR%.env) do (
        set %%a=%%b
    )
)

if not defined SERVER_URL (
    echo ERROR: SERVER_URL is not set. Copy .env.example to .env and configure it.
    exit /b 1
)

if not defined NODE_NAME set NODE_NAME=worker-%COMPUTERNAME%
if not defined POLL_INTERVAL set POLL_INTERVAL=3
if not defined HEARTBEAT_INTERVAL set HEARTBEAT_INTERVAL=30

echo Starting training worker...
echo   Server: %SERVER_URL%
echo   Name:   %NODE_NAME%
echo   Poll:   %POLL_INTERVAL%s, Heartbeat: %HEARTBEAT_INTERVAL%s

cd /d %SCRIPT_DIR%
set PYTHONPATH=%PROJECT_ROOT%
python worker.py
