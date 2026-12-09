"""Summarise data-runtime/replay-focus.jsonl (HP series recorded by replay_watch.py) — how top players distribute
damage and which enemy they kill first, compared with our engine's starting danger (base_danger + threat_adj).

Usage: .venv/Scripts/python.exe -X utf8 tools/claude/analyze_replay_focus.py [-v]
Per replay (-v): first focus (first enemy to lose 20%), death order with seconds, our engine's top-danger pick.
Totals: per monster how often it was the side's first kill / first focus, its mean kill rank; agreement rate between
top players' first kill and our engine's highest starting danger. Writes data-runtime/replay-focus-stats.json.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rta_local.threat import base_danger  # noqa: E402
from rta_local.match_review import threat_adj  # noqa: E402

kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
V = '-v' in sys.argv


def nm(c):
    m = kb.get(str(c)) or {}
    return m.get('name_ko') or m.get('name') or str(c)


def smooth(hp):
    out = []
    for i in range(len(hp)):
        win = sorted(v for _, v in hp[max(0, i - 1):i + 2])
        out.append((hp[i][0], win[len(win) // 2]))
    return out


def analyse(rec):
    slots = {k: v for k, v in rec['slots'].items() if v.get('cid')}
    end = max((p[0] for v in slots.values() for p in v['hp']), default=0)
    res = {}
    for k, v in slots.items():
        s = smooth(v['hp'])
        last_t, last_hp = s[-1]
        dead = end - last_t > 10 and last_hp < .4
        first20 = next((t for t, h in s if h <= .8), None)
        res[k] = {'cid': v['cid'], 'death': last_t if dead else None, 'first20': first20, 'min': min(h for _, h in s)}
    sides = {}
    for row, attacker in (('top', 'bottom'), ('bottom', 'top')):
        team = {k: r for k, r in res.items() if k.startswith(row)}
        deaths = sorted((r['death'], r['cid']) for r in team.values() if r['death'] is not None)
        focus = sorted((r['first20'], r['cid']) for r in team.values() if r['first20'] is not None)
        engine = max(team.values(), key=lambda r: base_danger(r['cid']) + threat_adj(r['cid']))['cid'] if team else None
        sides[attacker] = {'targets': [r['cid'] for r in team.values()], 'deaths': deaths, 'focus': focus,
                           'engine_top': engine}
    return sides


rows = [json.loads(l) for l in (ROOT / 'data-runtime/replay-focus.jsonl').read_text(encoding='utf8').splitlines() if l.strip()]
first_kill, first_focus, fielded, kill_rank = Counter(), Counter(), Counter(), defaultdict(list)
agree = total = 0
for rec in rows:
    if not rec.get('layout_ok'):
        continue
    sides = analyse(rec)
    for attacker, s in sides.items():
        for c in s['targets']:
            fielded[c] += 1
        for i, (_, c) in enumerate(s['deaths']):
            kill_rank[c].append(i + 1)
        if s['deaths']:
            first_kill[s['deaths'][0][1]] += 1
            total += 1; agree += s['deaths'][0][1] == s['engine_top']
        if s['focus']:
            first_focus[s['focus'][0][1]] += 1
        if V:
            print(rec['key'], attacker, 'focus', ' > '.join('%s@%ds' % (nm(c), t) for t, c in s['focus'][:3]),
                  '| deaths', ' > '.join('%s@%ds' % (nm(c), t) for t, c in s['deaths']),
                  '| engine', nm(s['engine_top']))
print('replays', sum(1 for r in rows if r.get('layout_ok')), '/', len(rows), '; sides with a kill', total,
      '; engine top-danger == first kill: %d/%d' % (agree, total))
print('first kill rate (>=2 fielded):', ', '.join('%s %d/%d' % (nm(c), first_kill[c], n) for c, n in
                                                  sorted(fielded.items(), key=lambda kv: -first_kill[kv[0]] / kv[1]) if n >= 2 and first_kill[c]))
print('first focus:', ', '.join('%s %d' % (nm(c), n) for c, n in first_focus.most_common(15)))
print('mean kill rank (>=2 kills):', ', '.join('%s %.1f(%d)' % (nm(c), sum(v) / len(v), len(v)) for c, v in
                                               sorted(kill_rank.items(), key=lambda kv: sum(kv[1]) / len(kv[1])) if len(v) >= 2))
(ROOT / 'data-runtime/replay-focus-stats.json').write_text(json.dumps({
    'replays': len(rows), 'first_kill': first_kill, 'first_focus': first_focus, 'fielded': fielded,
    'kill_rank': kill_rank, 'engine_agree': [agree, total]}, ensure_ascii=False, indent=1), encoding='utf8')
