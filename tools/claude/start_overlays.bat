@echo off
rem 2026-11-30 17:30: (re)start the click-through threat/power overlay per account (normally started by the manager)
cd /d "%~dp0..\.."
start "" /b ".venv\Scripts\pythonw.exe" -X utf8 tools\wa_threat_overlay.py account1
start "" /b ".venv\Scripts\pythonw.exe" -X utf8 tools\wa_threat_overlay.py account2
start "" /b ".venv\Scripts\pythonw.exe" -X utf8 tools\wa_threat_overlay.py account3
