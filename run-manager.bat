@echo off
cd /d "%~dp0"
rem 2026-11-28 design 31: wa_audit background audit (single instance; never touches the game)
start "" /b ".venv\Scripts\pythonw.exe" -X utf8 -m wa_audit.watch
rem 2026-11-30 recording storage: banner crop, JPEG re-save (1 day), replay zip (3 days), delete after 7 days (single instance, every 6 h)
start "" /b ".venv\Scripts\pythonw.exe" -X utf8 tools\claude\storage_maintenance.py --daemon
".venv\Scripts\python.exe" -X utf8 -m rta_local gui
pause
