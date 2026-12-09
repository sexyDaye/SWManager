"""2026-11-29 user: "3개 계정 모두 5판 더 진행 … 5판 완료 후 … 월드아레나 중지".

Usage: .venv/Scripts/python.exe -X utf8 -u tools/claude/finish_after_n.py account1=12 account2=10 account3=14
(targets = today's completed World Arena matches in data-runtime/world-arena.sqlite3 when the account must stop).
While an account plays its last match (completed == target-1 and its latest WA action is in-match), its
data-runtime/WA_REVIEW_HOLD-<account> is written so no further match is queued; once the target is reached the account
gets 'dungeon:death' (normal management, World Arena stopped) and the hold file is removed. Prints one line per event.
"""
import re
import sqlite3
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = str(ROOT / '.venv/Scripts/python.exe')
targets = dict((a, int(n)) for a, n in (x.split('=') for x in sys.argv[1:]))
held, done, seen = set(), set(), {}
IN_MATCH = {'pick', 'confirm_pick', 'ban', 'confirm_ban', 'leader', 'confirm_leader', 'skill', 'target', 'queue'}


def completed():
    db = sqlite3.connect(ROOT / 'data-runtime/world-arena.sqlite3')
    try:
        return dict(db.execute("select account,count(*) from rta_matches where day=? group by account",
                               (date.today().isoformat(),)).fetchall())
    finally:
        db.close()


def last_action(account):
    pat = re.compile(account + r' world_arena action=(\w+)')
    with open(ROOT / 'data-runtime/runtime.log', 'rb') as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - 400000))
        tail = fh.read().decode('utf8', 'replace').splitlines()
    for line in reversed(tail):
        m = pat.search(line)
        if m:
            return m.group(1)
    return None


print(time.strftime('%H:%M:%S'), 'start', targets, 'now', completed(), flush=True)
while len(done) < len(targets):
    counts = completed()
    for acc, target in targets.items():
        if acc in done:
            continue
        n = counts.get(acc, 0)
        if n != seen.get(acc):
            seen[acc] = n
            print(time.strftime('%H:%M:%S'), acc, 'completed', n, '/', target, flush=True)
        hold = ROOT / 'data-runtime' / ('WA_REVIEW_HOLD-%s' % acc)
        if n >= target:
            hold.write_text('finish_after_n', encoding='utf8')
            out = subprocess.run([PY, '-X', 'utf8', str(ROOT / 'tools/claude/queue_command.py'), acc, 'dungeon:death'],
                                 capture_output=True, text=True, encoding='utf8', errors='replace').stdout.strip()
            hold.unlink(missing_ok=True)
            done.add(acc)
            print(time.strftime('%H:%M:%S'), acc, 'DONE -> dungeon:death', out[-120:], flush=True)
        elif n == target - 1 and acc not in held and last_action(acc) in IN_MATCH:
            hold.write_text('finish_after_n', encoding='utf8')
            held.add(acc)
            print(time.strftime('%H:%M:%S'), acc, 'last match in progress -> hold placed', flush=True)
    time.sleep(10)
print(time.strftime('%H:%M:%S'), 'ALL DONE', completed(), flush=True)
