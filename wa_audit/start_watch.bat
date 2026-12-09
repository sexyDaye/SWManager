@echo off
cd /d "%~dp0.."
start "" /b ".venv\Scripts\pythonw.exe" -X utf8 -m wa_audit.watch
