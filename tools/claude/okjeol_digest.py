"""옥절 compact feedback digest (2026-11-29, user: 토큰을 가장 적게 쓰면서 효율적으로 피드백).

Usage:  .venv/Scripts/python.exe -X utf8 tools/claude/okjeol_digest.py [N=3]
Reads data-runtime/okjeol-digest.jsonl (one line per 옥절 match, written by rta_local/match_review.write_digest)
and runtime.log 'account2 turn latency' lines, prints ~10-15 lines:
  - one line per match: result, our picks (first = opener), opponents + our ban, top enemy damage (start threat rank),
    identification fail %, off-target turns, 20s+ waits / lockouts
  - window totals: W-L, turn latency p50/p90/max (target), repeat killers with their current threat_adj
  - CANDIDATES: enemies that dealt >=50% in >=2 losses of the window or ranked >=2 when dealing >=60% in a loss
Read this every 3 matches instead of the long review sections.
"""
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
N = int(sys.argv[1]) if len(sys.argv) > 1 else 3
kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8')).get('monsters', {})
adj = json.loads((ROOT / 'data-reference/power-corrections.json').read_text(encoding='utf8')).get('threat_adj', {})


def nm(c):
    m = kb.get(str(c)) or {}
    return m.get('name_ko') or m.get('name') or str(c)


rows = []
path = ROOT / 'data-runtime/okjeol-digest.jsonl'
if path.exists():
    rows = [json.loads(l) for l in path.read_text(encoding='utf8').splitlines() if l.strip()]
rows = rows[-N:]
if not rows:
    print('no digest rows yet');sys.exit(0)
res = Counter(r['result'] for r in rows)
print('옥절 최근 %d판: %d승 %d패 (%s ~ %s)' % (len(rows), res['victory'], res['defeat'], rows[0]['at'], rows[-1]['at']))
for r in rows:
    picks = '>'.join(nm(c) for c in r['picks'])
    opp = ','.join(nm(c) for c in r['opponents'])
    top = '%s %d%%(위협%s위)' % (nm(r['top']), round(100 * r['damage'].get(r['top'], 0)), r['top_rank'] or '?') if r['top'] else '-'
    print('%s %s | 픽 %s | 상대 %s 밴 %s | 최다피해 %s | 식별실패 %s%% 비최고타겟 %s 20초공백 %s 행동불능 %s' % (
        r['at'][11:], {'victory': '승', 'defeat': '패'}.get(r['result'], r['result']), picks, opp, nm(r['ban']), top,
        r['idfail'], r['off_target'], r.get('gaps20'), r.get('lockouts')))
# turn latency in the window
start = datetime.strptime(rows[0]['at'], '%Y-%m-%d %H:%M')
lat = []
log = ROOT / 'data-runtime/runtime.log'
pat = re.compile(r'^(\S+ \S+),\d+ INFO account2 turn latency ms skill=\S+ target=(\d+)')
with open(log, encoding='utf8', errors='replace') as fh:
    for line in fh:
        if 'account2 turn latency' not in line:
            continue
        m = pat.match(line)
        if m and datetime.strptime(m.group(1), '%Y-%m-%d %H:%M:%S') >= start:
            lat.append(int(m.group(2)))
if lat:
    v = sorted(lat)
    print('턴 지연(대상 입력) ms p50/p90/max %d/%d/%d (%d턴, 1초 이내 %d%%)' % (
        v[len(v) // 2], v[int(len(v) * .9)], v[-1], len(v), round(100 * sum(x <= 1000 for x in v) / len(v))))
# repeat killers / candidates
kills = defaultdict(list)
for r in rows:
    for c, share in r['damage'].items():
        if share >= .5:
            kills[c].append((r['result'], share, r['top_rank'] if c == r['top'] else None))
cand = []
for c, evs in kills.items():
    losses = [e for e in evs if e[0] == 'defeat']
    if len(losses) >= 2 or any(e[1] >= .6 and (e[2] or 0) >= 2 for e in losses):
        cand.append('%s(%s, 현재 adj %s)' % (nm(c), '/'.join('%s%d%%' % ('패' if e[0] == 'defeat' else '승', round(100 * e[1])) for e in evs),
                                          (adj.get(str(c)) or {}).get('value', 0)))
print('보정 후보: ' + (', '.join(cand) if cand else '없음'))
own = Counter();ownw = Counter()
for r in rows:
    for c in r['picks']:
        own[c] += 1;ownw[c] += r['result'] == 'victory'
print('우리 픽 승패: ' + ', '.join('%s %d/%d' % (nm(c), ownw[c], n) for c, n in own.most_common()))
