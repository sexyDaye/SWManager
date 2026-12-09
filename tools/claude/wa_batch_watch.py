"""Event stream for Claude's Monitor (2026-12-01): one line per pause/error and per 10 finished WA matches.

Usage:  .venv/Scripts/python.exe -X utf8 -u tools/claude/wa_batch_watch.py "2026-12-01 08:47" [batch=10]
Read-only. Polls every 20 s:
  - new runtime.log lines: 'paused: ', 'worker error', 'Traceback', 'world_arena stalled=', 'maintenance'
  - wa_audit matches.csv rows since the start time; prints 'BATCH <account> <n>' at every multiple of batch.
"""
import csv
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
since = datetime.strptime(sys.argv[1], '%Y-%m-%d %H:%M')
batch = int(sys.argv[2]) if len(sys.argv) > 2 else 10
CSV = {'account1': 'account1', 'account2': 'okjeol', 'account3': 'account3'}
LOG = ROOT / 'data-runtime/runtime.log'
interesting = re.compile(r'paused: |worker error|Traceback|world_arena stalled=|maintenance|entry_unacknowledged')
pos = os.path.getsize(LOG)
done = {a: 0 for a in CSV}


def count(folder):
    p = ROOT / 'wa_audit/logs' / folder / 'matches.csv'
    if not p.exists():
        return 0, ''
    n = 0; w = 0
    with open(p, encoding='utf-8-sig') as fh:
        for r in csv.DictReader(fh):
            try:
                end = datetime.strptime(r['day'] + ' ' + r['end'], '%Y-%m-%d %H:%M:%S')
            except (ValueError, KeyError):
                continue
            if end >= since:
                n += 1; w += r['result'] == 'victory'
    return n, f'{w}W{n - w}L'


for acc, folder in CSV.items():
    done[acc] = count(folder)[0] // batch
print('watch start', datetime.now().strftime('%H:%M:%S'), {a: count(f)[0] for a, f in CSV.items()}, flush=True)
while True:
    try:
        size = os.path.getsize(LOG)
        if size < pos:
            pos = 0
        if size > pos:
            with open(LOG, 'rb') as fh:
                fh.seek(pos)
                data = fh.read(size - pos)
            pos = size
            for line in data.decode('utf8', 'replace').splitlines():
                if interesting.search(line) and 'stalled=stale_frame' not in line:
                    print(line[11:19], line[24:220], flush=True)
        for acc, folder in CSV.items():
            n, wl = count(folder)
            if n // batch > done[acc]:
                done[acc] = n // batch
                print(f'BATCH {acc} {n} matches {wl}', flush=True)
    except Exception as exc:  # keep watching
        print('watch error', exc, flush=True)
    time.sleep(20)
