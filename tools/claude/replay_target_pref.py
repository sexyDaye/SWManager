"""Target preference of top players from recorded replays (2026-11-29, user: 60경기 반영해서 로직 수정).

Input: data-runtime/replay-actions.jsonl (analyze_replay_rec.py) + data-runtime/replay-focus.jsonl (slots / HP series).
1. Single-target choice: every named action that damaged exactly one enemy is a choice among the enemies alive at that
   moment. Per monster: chosen / opportunities and the expected count (sum of 1/alive). ratio > 1 = top players hit it
   more than chance. Written to data-reference/replay-target-pref.json for rta_local.threat (replay prior).
2. Hard CC (stun/freeze/sleep) on exactly one enemy: was it the side's current focus (the enemy that took the most
   damage from that side in its previous 3 named actions) or another one? And was the target already disabled?
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/replay_target_pref.py
"""
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rta_local.threat import base_danger  # noqa: E402
from rta_local.match_review import threat_adj  # noqa: E402

kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
HARD = {'stun', 'freeze', 'sleep'}


def nm(c):
    m = kb.get(str(c)) or {}
    return m.get('name_ko') or m.get('name') or str(c)


recs = {}
for l in (ROOT / 'data-runtime/replay-focus.jsonl').read_text(encoding='utf8').splitlines():
    if l.strip():
        r = json.loads(l)
        if r.get('layout_ok'):
            recs[r['key']] = r
acts = defaultdict(list)
for l in (ROOT / 'data-runtime/replay-actions.jsonl').read_text(encoding='utf8').splitlines():
    if l.strip():
        a = json.loads(l)
        if a['key'] in recs:
            acts[a['key']].append(a)

chosen, opp, expected = Counter(), Counter(), defaultdict(float)
cc_focus = cc_other = cc_repeat = cc_total = 0
cc_rank = Counter()
for key, rec in recs.items():
    span = {}
    for k, v in rec['slots'].items():
        if v.get('cid') and v['hp']:
            span[v['cid']] = (v['hp'][0][0], v['hp'][-1][0], k.split(':')[0])
    hist = defaultdict(list)       # side -> [(target damage dict)]
    for a in sorted(acts[key], key=lambda a: a['t']):
        side = a['side']
        # 2026-11-30 16:45: an AoE that visibly hit one enemy (27% of actions) or a passive banner (20%) is not a
        # target choice; they still count as damage toward the side's focus.
        if a.get('aoe') or a.get('passive'):
            if a['damage']:
                hist[side].append(a['damage'])
            continue
        alive = [c for c, (t0, t1, s) in span.items() if s != side and t0 - 1 <= a['t'] <= t1 + 1]
        if len(a['damage']) == 1 and alive:
            tgt = next(iter(a['damage']))
            if tgt in alive:
                chosen[tgt] += 1
                for c in alive:
                    opp[c] += 1; expected[c] += 1 / len(alive)
        hard = [c for c, effs in a['new_debuffs'].items() if set(effs) & HARD]
        if len(hard) == 1 and len(a['damage']) <= 1:
            cc_total += 1
            focus = Counter()
            for d in hist[side][-3:]:
                for c, v in d.items():
                    focus[c] += v
            if focus and hard[0] == focus.most_common(1)[0][0]:
                cc_focus += 1
            else:
                cc_other += 1
            ranked = sorted(alive, key=lambda e: -(base_danger(e) + threat_adj(e)))
            cc_rank[ranked.index(hard[0]) + 1 if hard[0] in ranked else None] += 1
        if a['damage']:
            hist[side].append(a['damage'])

rows = []
for c in opp:
    if opp[c] >= 6:
        rows.append((chosen[c] / expected[c], c))
rows.sort(reverse=True)
print('replays', len(recs), 'single-target choices', sum(chosen.values()))
print('hit more than chance:', ', '.join('%s %.2f (%d/%d)' % (nm(c), r, chosen[c], opp[c]) for r, c in rows[:15]))
print('hit less than chance:', ', '.join('%s %.2f (%d/%d)' % (nm(c), r, chosen[c], opp[c]) for r, c in rows[-15:]))
print('single hard CC %d: on current focus %d, on another enemy %d; by our danger rank %s' % (
    cc_total, cc_focus, cc_other, dict(sorted(cc_rank.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)))))
(ROOT / 'data-reference/replay-target-pref.json').write_text(json.dumps({
    'built': time.strftime('%Y-%m-%d %H:%M'), 'replays': len(recs),
    'source': '월드아레나 관전 리플레이 녹화(심판자 3), tools/claude/replay_watch.py → analyze_replay_rec.py → replay_target_pref.py',
    'pref': {c: [chosen[c], opp[c], round(expected[c], 2)] for c in opp},
    'cc': {'single': cc_total, 'on_focus': cc_focus, 'other': cc_other,
           'rank': {str(k): v for k, v in cc_rank.items()}}}, ensure_ascii=False, indent=0), encoding='utf8')
