"""세 계정 월드아레나 점검 (2026-12-01, 사용자: 10판 단위로 특이사항 체크해서 개선).

Usage:  .venv/Scripts/python.exe -X utf8 tools/claude/wa_batch_check.py --since "2026-12-01 09:00" [--last 10]
Read-only. Sources:
  - wa_audit/logs/{account1,okjeol,account3}/matches.csv  (one row per finished match, written by wa_audit.watch)
  - data-runtime/runtime.log since --since (reads only the tail that covers the window)
Prints per account: W-L, per-match line (lethal enemy/start rank, off-target, guard rejects, stalls),
then log counters: input/guard rejects by reason, stalls, pauses, worker errors, turn latency p50/p90/max.
"""
import argparse
import csv
import os
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAMES = {'account1': '다에', 'account2': '옥절', 'account3': '희옥'}
CSV = {'account1': 'account1', 'account2': 'okjeol', 'account3': 'account3'}

ap = argparse.ArgumentParser()
ap.add_argument('--since', required=True)
ap.add_argument('--last', type=int, default=0, help='only the last N matches per account (0 = all since)')
a = ap.parse_args()
since = datetime.strptime(a.since, '%Y-%m-%d %H:%M')


def log_tail(path, since):
    """Lines at/after `since`, reading backwards in chunks so the 90 MB log is not scanned."""
    key = since.strftime('%Y-%m-%d %H:%M:%S').encode()
    size = os.path.getsize(path)
    with open(path, 'rb') as fh:
        pos = size
        step = 4 << 20
        while pos > 0:
            pos = max(0, pos - step)
            fh.seek(pos)
            fh.readline()
            first = fh.readline()
            if not first or first[:19] < key:
                break
        fh.seek(pos)
        if pos:
            fh.readline()
        for raw in fh:
            if raw[:19] >= key:
                yield raw.decode('utf8', 'replace').rstrip('\n')


rows = {}
for acc, folder in CSV.items():
    p = ROOT / 'wa_audit/logs' / folder / 'matches.csv'
    out = []
    if p.exists():
        with open(p, encoding='utf-8-sig') as fh:
            for r in csv.DictReader(fh):
                try:
                    end = datetime.strptime(r['day'] + ' ' + r['end'], '%Y-%m-%d %H:%M:%S')
                except ValueError:
                    continue
                if end >= since:
                    out.append(r)
    rows[acc] = out[-a.last:] if a.last else out

pat_rej = re.compile(r' (account\d) RTA (input|guard) rejected (\w+): (\w+)')
pat_stall = re.compile(r' (account\d) world_arena stalled=(\w+)')
pat_pause = re.compile(r' (account\d) paused: (.+)$')
pat_lat = re.compile(r' (account\d) turn latency ms skill=(\S+) target=(\d+)')
pat_err = re.compile(r' (account\d).*(worker error|Traceback|Exception)')
pat_close = re.compile(r' (account\d) world_arena action=close_result')
rej = defaultdict(Counter); stall = defaultdict(Counter); pause = defaultdict(list); lat = defaultdict(list)
err = defaultdict(list); closes = Counter(); misc = defaultdict(Counter)
for line in log_tail(ROOT / 'data-runtime/runtime.log', since):
    if (m := pat_rej.search(line)):
        rej[m[1]][f'{m[2]}:{m[3]}:{m[4]}'] += 1
    elif (m := pat_stall.search(line)):
        stall[m[1]][m[2]] += 1
    elif (m := pat_pause.search(line)):
        pause[m[1]].append(line[11:19] + ' ' + m[2][:80])
    elif (m := pat_lat.search(line)):
        lat[m[1]].append(int(m[3]))
    elif (m := pat_close.search(line)):
        closes[m[1]] += 1
    elif (m := pat_err.search(line)):
        err[m[1]].append(line[11:19] + ' ' + line[24:200])
    for word in ('entry_unacknowledged', 'misnamed', 'retire_interrupted', 'remote_command_timeout', 'maintenance'):
        if word in line and (m := re.search(r' (account\d) ', line)):
            misc[m[1]][word] += 1

for acc in ('account1', 'account2', 'account3'):
    rs = rows[acc]
    res = Counter(r['result'] for r in rs)
    print(f'== {NAMES[acc]}({acc}) 판정 {len(rs)}판 {res["victory"]}승 {res["defeat"]}패 (close_result 로그 {closes[acc]}회)')
    for r in rs:
        print('  %s %s 리더 %s 밴 %s | 최다피해 %s %s(시작위협 %s위) 턴%s 비최고 %s 무적타 %s 보호타 %s 무피해 %s 가드거절 %s 정체 %s%s' % (
            r['end'][:5], {'victory': '승', 'defeat': '패'}.get(r['result'], r['result']), r['leader'] or '-', r['ban'] or '-',
            r['lethal'] or '-', r['lethal_share'] or '', r['lethal_start_rank'] or '?', r['turns'], r['not_top_threat'],
            r['hit_invincible'], r['hit_guarded'], r['target_no_drop'], r['guard_rejects'], r['stalls'],
            ' 자동픽의심' if r['auto_pick_suspected'] == 'True' else ''))
    v = sorted(lat[acc])
    if v:
        print('  대상 입력 지연 ms p50/p90/max %d/%d/%d (%d턴, 1초 이내 %d%%)' % (
            v[len(v) // 2], v[int(len(v) * .9)], v[-1], len(v), round(100 * sum(x <= 1000 for x in v) / len(v))))
    if rej[acc]:
        print('  거절: ' + ', '.join(f'{k} {n}' for k, n in rej[acc].most_common(8)))
    if stall[acc]:
        print('  정체: ' + ', '.join(f'{k} {n}' for k, n in stall[acc].most_common()))
    if misc[acc]:
        print('  기타: ' + ', '.join(f'{k} {n}' for k, n in misc[acc].most_common()))
    for p in pause[acc][-6:]:
        print('  정지 ' + p)
    for e in err[acc][-4:]:
        print('  오류 ' + e)
