"""Summarise data-runtime/replay-drafts.jsonl (심판자 3+ replays read by replay_drafts.py).

Usage: .venv/Scripts/python.exe -X utf8 tools/claude/analyze_replay_drafts.py [--accepted] [--by account2|account3]
(account2 = 심판자 3 replays, account3 = 전설 1 replays, from 2026-11-29 15:58)
Prints: matches, top picks, ban rate per monster (banned / times fielded = how threatening top players find it),
leader choices, win rate per monster (min 5 games), frequent pairs with win rate, 옥절 favorites seen.
Writes data-runtime/replay-draft-stats.json for the draft policy.
"""
import itertools
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
fav = {str(c) for c in json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']}
only_acc = '--accepted' in sys.argv
rows = [json.loads(l) for l in (ROOT / 'data-runtime/replay-drafts.jsonl').read_text(encoding='utf8').splitlines() if l.strip()]
_seen = set()
rows = [r for r in rows if not (r['key'] in _seen or _seen.add(r['key']))]  # 2 collectors (account2·3) may overlap
if '--by' in sys.argv:
    rows = [r for r in rows if r.get('by', 'account2') == sys.argv[sys.argv.index('--by') + 1]]
if only_acc:
    rows = [r for r in rows if not r.get('skipped_light_dark')]


def nm(c):
    m = kb.get(str(c)) or {}
    return m.get('name_ko') or m.get('name') or str(c)


picks, bans, leads, wins, games = Counter(), Counter(), Counter(), Counter(), Counter()
pair_g, pair_w = Counter(), Counter()
single = Counter()
for r in rows:
    for side, res in (('left', r.get('left_result')), ('right', r.get('right_result') or
                                                        ({'win': 'lose', 'lose': 'win'}.get(r.get('left_result'))))):
        team = [p for p in r[side] if p['cid']]
        if len(team) < 4:
            continue
        single[team[0]['cid']] += 1
        for p in team:
            picks[p['cid']] += 1
            bans[p['cid']] += p['banned']
            leads[p['cid']] += p['leader']
        fielded = [p['cid'] for p in team if not p['banned']]
        if res in ('win', 'lose'):
            for c in fielded:
                games[c] += 1; wins[c] += res == 'win'
            for a, b in itertools.combinations(sorted(fielded), 2):
                pair_g[(a, b)] += 1; pair_w[(a, b)] += res == 'win'
print('matches', len(rows), '(accepted only)' if only_acc else '(all)')
print('top picks:', ', '.join('%s %d' % (nm(c), n) for c, n in picks.most_common(25)))
print('ban rate (>=6 picks):', ', '.join('%s %d/%d' % (nm(c), bans[c], n) for c, n in
                                         sorted(picks.items(), key=lambda kv: -bans[kv[0]] / kv[1]) if n >= 6)[:900])
print('leaders:', ', '.join('%s %d' % (nm(c), n) for c, n in leads.most_common(12)))
print('single-slot (opener or last pick):', ', '.join('%s %d' % (nm(c), n) for c, n in single.most_common(12)))
wr = sorted(((wins[c] / g, g, c) for c, g in games.items() if g >= 5), reverse=True)
print('win rate (>=5 fielded):', ', '.join('%s %d/%d' % (nm(c), wins[c], g) for _, g, c in wr))
pr = sorted(((pair_w[k] / g, g, k) for k, g in pair_g.items() if g >= 4), reverse=True)
print('pairs (>=4):', ', '.join('%s+%s %d/%d' % (nm(a), nm(b), pair_w[(a, b)], g) for _, g, (a, b) in pr[:25]))
print('옥절 즐겨찾기 등장:', ', '.join('%s %d(밴 %d, 승 %d/%d)' % (nm(c), picks[c], bans[c], wins[c], games[c])
                                   for c in sorted(fav, key=lambda c: -picks[c]) if picks[c]))
(ROOT / 'data-runtime/replay-draft-stats.json').write_text(json.dumps({
    'matches': len(rows), 'picks': picks, 'bans': bans, 'leaders': leads, 'games': games, 'wins': wins,
    'pairs': {'%s|%s' % k: [g, pair_w[k]] for k, g in pair_g.items()}}, ensure_ascii=False, indent=1), encoding='utf8')
# 2026-11-29 18:30: conditional ban preference of top players (banned / fielded among the five) from EVERY replay read
# (both collectors, light/dark matches included — the opponent's ban choice does not depend on our runes).
# DraftPolicy.ban() adds REPLAY_BAN_WEIGHT * (shrunk rate - base) per opponent monster (design 28).
_all = [json.loads(l) for l in (ROOT / 'data-runtime/replay-drafts.jsonl').read_text(encoding='utf8').splitlines() if l.strip()]
# 2026-11-30: matches recorded by replay_watch.py (replay-focus.jsonl, same left/right pick+ban rows) count too.
_focus = ROOT / 'data-runtime/replay-focus.jsonl'
if _focus.exists():
    _all += [json.loads(l) for l in _focus.read_text(encoding='utf8').splitlines() if l.strip()]
_k, bp = set(), defaultdict(lambda: [0, 0])
for r in _all:
    if r['key'] in _k:
        continue
    _k.add(r['key'])
    for side in ('left', 'right'):
        team = [p for p in r[side] if p['cid']]
        if len(team) == 5 and sum(p['banned'] for p in team) == 1:
            for p in team:
                bp[p['cid']][0] += p['banned']; bp[p['cid']][1] += 1
(ROOT / 'data-reference/replay-ban-pref.json').write_text(json.dumps({
    'built': __import__('time').strftime('%Y-%m-%d %H:%M'), 'matches': len(_k),
    'source': '월드아레나 관전 리플레이 정보창(심판자3·전설1), tools/claude/replay_drafts.py',
    'ban_fielded': {c: v for c, v in sorted(bp.items(), key=lambda kv: -kv[1][1])}}, ensure_ascii=False, indent=0), encoding='utf8')
print('replay-ban-pref.json:', len(bp), 'monsters from', len(_k), 'matches')

