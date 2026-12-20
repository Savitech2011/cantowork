@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe cantowork.py %*
pause
