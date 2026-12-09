@echo off
rem 2026-11-30: start the recording storage maintenance daemon alone (normally started by run-manager.bat)
cd /d "%~dp0..\.."
start "" /b ".venv\Scripts\pythonw.exe" -X utf8 tools\claude\storage_maintenance.py --daemon
