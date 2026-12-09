@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\pythonw.exe" connect_kakao.py
