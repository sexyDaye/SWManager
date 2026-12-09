@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -X utf8 -m rta_local start --accounts account1 account2 --matches 30
pause
