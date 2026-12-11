"""2026-12-12 00:5x user: "칸다소바 월드아레나 완료하면 다른계정 조건없이 PC 무조건 종료해줘".

Usage: pythonw -X utf8 tools/claude/shutdown_after_wa.py ACCOUNT_KEY [fallback HH:MM]
Polls data-runtime/ledger.sqlite3 flag ACCOUNT_KEY/world_arena_task every 15 s. When its World Arena batch is no
longer enabled (wings 0 / stopped), or at the fallback time, it closes the manager window, removes
data-runtime/RESTART_HOLD (memory: a left hold blocks the morning auto-start) and shuts the PC down. Other accounts
are not waited for. Log: data-runtime/shutdown-after-wa.log.
"""
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KEY = sys.argv[1] if len(sys.argv) > 1 else 'account3#hunik'
FALLBACK = sys.argv[2] if len(sys.argv) > 2 else '05:00'
LOG = ROOT / 'data-runtime' / 'shutdown-after-wa.log'


def log(text):
    with open(LOG, 'a', encoding='utf-8') as fh:
        fh.write(time.strftime('%Y-%m-%d %H:%M:%S ') + text + '\n')


def task():
    db = sqlite3.connect(ROOT / 'data-runtime' / 'ledger.sqlite3', timeout=10)
    try:
        row = db.execute("select value from account_flags where account=? and name='world_arena_task'", (KEY,)).fetchone()
        return json.loads(row[0]) if row else {}
    finally:
        db.close()


log('start: waiting for %s World Arena to finish (fallback %s)' % (KEY, FALLBACK))
seen = None
done_since = None
while True:
    try:
        t = task()
    except Exception as exc:
        log('read failed: %r' % exc)
        time.sleep(15)
        continue
    state = (t.get('enabled'), t.get('phase'), t.get('remaining'), (t.get('summary') or {}).get('played'))
    if state != seen:
        seen = state
        log('task enabled=%s phase=%s remaining=%s played=%s' % state)
    finished = t.get('enabled') is not True
    if finished:
        done_since = done_since or time.time()
    else:
        done_since = None
    late = time.strftime('%H:%M') == FALLBACK
    if (done_since and time.time() - done_since >= 30) or late:
        log('finished (%s) -> shutdown' % ('fallback time' if late and not done_since else 'world arena done'))
        break
    time.sleep(15)

ps = ("$p = Get-Process python,pythonw -ErrorAction SilentlyContinue | ? MainWindowTitle -like 'Summoners*'; "
      "foreach ($x in $p) { $x.CloseMainWindow() | Out-Null }")
subprocess.run(['powershell', '-NoProfile', '-Command', ps], capture_output=True)
time.sleep(25)
(ROOT / 'data-runtime' / 'RESTART_HOLD').unlink(missing_ok=True)
log('manager closed, RESTART_HOLD cleared; shutdown /s /f /t 30')
subprocess.run(['shutdown', '/s', '/f', '/t', '30'])
