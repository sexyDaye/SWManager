"""Wait until the Trial of Ascension run needs attention (Claude's background watcher, 2026-12-16).

Exits when a world-arena batch finishes ('world_arena request finished'), when an account pauses (runtime.log 'WARNING accountN paused'), when a tower task of account1-3 stops being
enabled (finished or cancelled), or after --minutes. Prints the floors of every account at exit.
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/tower_watch.py [--minutes 50]
"""
import argparse
import json
import re
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / 'data-runtime' / 'runtime.log'


def towers():
    db = sqlite3.connect(f'file:{ROOT / "data-runtime" / "ledger.sqlite3"}?mode=ro', uri=True)
    out = {}
    for account, value in db.execute("select account,value from account_flags where name='tower_task'"):
        t = json.loads(value)
        out[account] = {k: t.get(k) for k in ('enabled', 'target', 'mode', 'phase', 'cleared', 'current_floor')}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--minutes', type=float, default=50)
    a = ap.parse_args()
    end = time.time() + a.minutes * 60
    offset = LOG.stat().st_size
    start = towers()
    live = {k for k, v in start.items() if v['enabled'] and k.split('#')[0] in ('account1', 'account2', 'account3')}
    reason = 'timeout'
    while time.time() < end:
        time.sleep(30)
        try:
            size = LOG.stat().st_size
            if size < offset:
                offset = 0
            with LOG.open('rb') as f:
                f.seek(offset)
                text = f.read().decode('utf8', 'replace')
            offset = size
            watched = {k.split('#')[0] for k in live}
            hit = [h for h in re.findall(r'.*WARNING account\d paused: \S+.*', text)
                   if re.search(r'WARNING (account\d)', h).group(1) in watched]
            done = re.findall(r'.*INFO account\d world_arena request finished.*', text)
            if done:
                reason = 'world arena finished: ' + ' | '.join(d[:120] for d in done)
                break
            if hit:
                reason = 'paused: ' + ' | '.join(h[:160] for h in hit)
                break
            now = towers()
            gone = [k for k in live if not now.get(k, {}).get('enabled')]
            if gone:
                reason = 'tower ended: ' + ', '.join(gone)
                break
        except OSError:
            continue
    print(reason)
    for k, v in sorted(towers().items()):
        print(k, json.dumps(v, ensure_ascii=False))


if __name__ == '__main__':
    main()
