@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -X utf8 -m swmanager --config manager-config.json diagnose
pause
