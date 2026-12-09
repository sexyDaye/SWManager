@echo off
rem 2026-12-02 16:45: replay studies started from a Claude session die when the Claude app updates (10:28 update
rem stopped all three for 6 h). Launch through explorer like run-manager.bat:  explorer.exe "<project>\run-replay-study.bat"
cd /d "%~dp0"
".venv\Scripts\python.exe" -X utf8 -c "import sys; sys.path.insert(0, '.'); from swmanager import replay_study as r; [print(a, r.start(a, 1000)) for a in ('account1', 'account2', 'account3')]" > data-runtime\replay-study-launch.log 2>&1
