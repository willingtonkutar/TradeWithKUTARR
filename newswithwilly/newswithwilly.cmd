@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=src"
"%~dp0.venv\Scripts\python.exe" -m src.main serve %*
endlocal
