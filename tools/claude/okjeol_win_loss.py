"""What separates 옥절's wins from losses (2026-11-29, user: 패배 원인을 제대로 분석하고 있나, 어떨 때 이기나).

Reads every data-runtime/wa-matchlog/*.jsonl of account2 (decision-time snapshots + final result) and computes per match:
  first_blood  which side lost a unit first ('us' / 'them' / None)
  hp5          ally/enemy HP sums after our 5th recorded turn (who is ahead early)
  balance1     power balance at our first turn (draft strength estimate)
  disabled     max ally_disabled_turns (how long we were locked)
  turns        our recorded turns
  protected    share of our damaging turns where the top-threat enemy was invincible/immune/defended
Prints win rate split by each factor and a per-loss cause label:
  draft (balance1 < -10), tempo (they killed first and we were disabled >= 2), race (they killed first),
  unkillable (top threat protected >= 40% of our turns), lost_lead (we killed first but lost).
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/okjeol_win_loss.py [days=5]
"""
import glob
import json
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DAYS = float(sys.argv[1]) if len(sys.argv) > 1 else 5
PROTECT = {'invincible', 'defend', 'immunity'}

rows = []
for f in glob.glob(str(ROOT / 'data-runtime/wa-matchlog/*.jsonl')):
    if os.path.getmtime(f) < time.time() - DAYS * 86400:
        continue
    turns, result = [], None
    try:
        for l in open(f, encoding='utf8'):
            d = json.loads(l)
            if d.get('account') != 'account2':
                break
            if 'result' in d:
                result = d['result']
            elif 'features' in d:
                turns.append(d)
    except (OSError, ValueError):
        continue
    if result not in ('victory', 'defeat') or len(turns) < 3:
        continue
    first = None
    for a, b in zip(turns, turns[1:]):
        fa, fb = a['features'], b['features']
        if fb.get('ally_alive', 4) < fa.get('ally_alive', 4) and first is None:
            first = 'them'
        if fb.get('enemy_alive', 4) < fa.get('enemy_alive', 4) and first is None:
            first = 'us'
    t5 = turns[min(5, len(turns) - 1)]['features']
    prot = tot = 0
    for d in turns:
        if not d.get('our_action') or not d['enemies']:
            continue
        top = max(d['enemies'], key=lambda e: e.get('threat') or 0)
        tot += 1; prot += bool(set(top.get('buffs') or ()) & PROTECT)
    rows.append({'win': result == 'victory', 'first': first, 'hp5': (t5.get('ally_hp_sum', 0), t5.get('enemy_hp_sum', 0)),
                 'balance1': turns[1]['features'].get('power_balance', 0), 'disabled': max(d['features'].get('ally_disabled_turns', 0) for d in turns),
                 'turns': len(turns), 'protected': prot / tot if tot else 0})


def split(name, key):
    groups = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r['win'])
    print('%-28s' % name, '  '.join('%s %d/%d(%d%%)' % (k, sum(v), len(v), round(100 * sum(v) / len(v))) for k, v in sorted(groups.items(), key=lambda kv: str(kv[0]))))


print('옥절 matches with logs (last %g days): %d, wins %d' % (DAYS, len(rows), sum(r['win'] for r in rows)))
split('first unit lost', lambda r: {'us': 'we kill first', 'them': 'they kill first', None: 'none'}[r['first']])
split('HP lead after 5 turns', lambda r: 'ahead' if r['hp5'][0] - r['hp5'][1] > .3 else 'behind' if r['hp5'][0] - r['hp5'][1] < -.3 else 'even')
split('draft power balance', lambda r: '<-10' if r['balance1'] < -10 else '>+10' if r['balance1'] > 10 else 'even')
split('we were disabled (turns)', lambda r: '0' if r['disabled'] == 0 else '1' if r['disabled'] == 1 else '2+')
split('top threat protected', lambda r: '>=40%' if r['protected'] >= .4 else '<40%')
causes = Counter()
for r in rows:
    if r['win']:
        continue
    if r['balance1'] < -10:
        causes['draft'] += 1
    elif r['protected'] >= .4:
        causes['unkillable top threat'] += 1
    elif r['first'] == 'them' and r['disabled'] >= 2:
        causes['tempo: locked + they killed first'] += 1
    elif r['first'] == 'them':
        causes['race: they killed first'] += 1
    elif r['first'] == 'us':
        causes['lost lead: we killed first'] += 1
    else:
        causes['other'] += 1
print('loss causes:', ', '.join('%s %d' % kv for kv in causes.most_common()))
