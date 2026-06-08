$env:PYTHONPATH = "C:\AlphaForge"
$env:QMT_HTTP_HOST = "0.0.0.0"
$env:BACKEND_URL = "http://162.14.115.79"
Set-Location "C:\AlphaForge"
& "C:\ProgramData\miniconda3\python.exe" -u -m trading.server *> C:\AlphaForge\qmt_start.log
