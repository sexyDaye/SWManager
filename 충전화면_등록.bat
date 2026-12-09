@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\python.exe" capture_recharge.py
if errorlevel 1 pause
