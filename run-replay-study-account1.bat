@echo off
rem 2026-12-02: one account's replay study (grade from swmanager/replay_study.TIERS). Launch via explorer.exe.
cd /d "%~dp0"
".venv\Scripts\python.exe" -X utf8 -c "import sys; sys.path.insert(0, '.'); from swmanager import replay_study as r; print('account1', r.start('account1', 1000))" > data-runtime\replay-study-launch.log 2>&1
