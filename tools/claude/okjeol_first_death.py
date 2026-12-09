"""Who of 옥절's team dies first, when, and to whom (2026-11-29 22:10, user: '먼저 잃는' 원인부터).

The match log keeps our units by screen position only (ally@x:y). Verified 22:30 on 92 matches (785 consistent turns,
36 misses ~4%): our four stand LEFT -> RIGHT in our pick order (draft-reasons pick records), banned one left out —
the same rule as the replays. The position that disappears when our alive count drops is the one that died. Killers: enemy skills seen
(enemy_skill_seen events) in the snapshot where our count dropped and the one before it.
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/okjeol_first_death.py [days=6]
"""
import glob
import re
import json
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DAYS = float(sys.argv[1]) if len(sys.argv) > 1 else 6
kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']


def nm(c):
    m = kb.get(str(c)) or {}
    return m.get('name_ko') or m.get('name') or str(c)


picks = {}
for pf in sorted(glob.glob(str(ROOT / 'data-runtime/draft-reasons/*.jsonl')))[-10:]:
    for l in open(pf, encoding='utf8'):
        try:
            d = json.loads(l)
        except ValueError:
            continue
        if d.get('account') == 'account2' and d.get('kind') in ('pick', 'ban'):
            order = picks.setdefault(d.get('match_id'), [])
            for c in d.get('own') or ():
                if c not in order:
                    order.append(str(c))


def xs_of(t):
    return [int(re.match(r'ally@(\d+)', x['id']).group(1)) for x in t['allies'] if str(x.get('id', '')).startswith('ally@')]


dead, dead_win, ambiguous, killer, killer_vs = Counter(), Counter(), 0, Counter(), defaultdict(Counter)
fielded, turn_at, first_side = Counter(), [], Counter()
pair_loss = Counter()
for f in glob.glob(str(ROOT / 'data-runtime/wa-matchlog/*.jsonl')):
    if os.path.getmtime(f) < time.time() - DAYS * 86400:
        continue
    T, res, team = [], None, []
    for l in open(f, encoding='utf8'):
        try:
            d = json.loads(l)
        except ValueError:
            continue
        if d.get('account') != 'account2':
            break
        if 'result' in d:
            res, team = d['result'], [str(c) for c in d.get('our_team') or ()]
        elif 'features' in d:
            T.append(d)
    if res not in ('victory', 'defeat') or len(T) < 3 or len(team) != 4:
        continue
    for c in team:
        fielded[c] += 1
    for i in range(1, len(T)):
        a, b = T[i - 1]['features'], T[i]['features']
        if b.get('enemy_alive', 4) < a.get('enemy_alive', 4):
            first_side['us'] += 1
            break
        if b.get('ally_alive', 4) < a.get('ally_alive', 4):
            first_side['them'] += 1
            match = Path(f).stem
            order = [c for c in picks.get(match, []) if c in team]
            full = next((sorted(xs_of(t)) for t in T if len(xs_of(t)) == 4), None)
            gone = []
            if len(order) == 4 and full:
                now = xs_of(T[i])
                gone = [order[k] for k, x in enumerate(full) if not any(abs(x - q) <= 1 for q in now)]
            if len(gone) != 1:
                later = {str(t.get('actor')) for t in T[i:] if t.get('actor')}
                gone = [c for c in team if c not in later]
            turn_at.append(i)
            if len(gone) == 1:
                dead[gone[0]] += 1; dead_win[gone[0]] += res == 'victory'
                ks = [e['cid'] for t in (T[i - 1], T[i]) for e in t.get('events') or () if e.get('kind') == 'enemy_skill_seen']
                for k in set(ks):
                    killer[k] += 1; killer_vs[gone[0]][k] += 1
            else:
                ambiguous += 1
            break
print('옥절 %g일 %d판: 먼저 처치 — 우리 %d, 상대 %d' % (DAYS, sum(first_side.values()), first_side['us'], first_side['them']))
print('상대가 먼저 처치한 판에서 우리 첫 사망(출전 대비, 이후 승):')
for c, n in dead.most_common(12):
    print('  %s %d/%d판 (%d%%) 이후 %d승 · 가해 %s' % (nm(c), n, fielded[c], round(100 * n / fielded[c]), dead_win[c],
          ', '.join('%s %d' % (nm(k), v) for k, v in killer_vs[c].most_common(3)) or '-'))
print('  판별 불가', ambiguous)
print('첫 사망 직전 보인 적 스킬:', ', '.join('%s %d' % (nm(k), v) for k, v in killer.most_common(12)))
if turn_at:
    turn_at.sort()
    print('첫 사망 시점(우리 턴 기록 순번) 중앙값', turn_at[len(turn_at) // 2])
# 2026-11-29 22:40: per-monster first-death record for DraftPolicy (account2 only; 옥절 outcome data)
(ROOT / 'data-runtime/okjeol-first-death.json').write_text(json.dumps({
    'built': time.strftime('%Y-%m-%d %H:%M'), 'days': DAYS,
    'first_death': {c: [dead[c], fielded[c]] for c in fielded}}, ensure_ascii=False, indent=0), encoding='utf8')

