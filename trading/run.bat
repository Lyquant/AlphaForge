@echo off
cd /d C:\AlphaForge
echo Starting server...
python -u -m trading.server > qmt_stdout.log 2>&1
echo Server process exited
