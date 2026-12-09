"""Does our draft engine rate the WINNING team higher? Paired winner-vs-loser test on top-player replays.

2026-11-30 16:55 (user: "Yes, drafts next" — after target choice turned out not to separate winners from losers).
Input: data-runtime/replay-drafts.jsonl (info popups) + replay-focus.jsonl (recorded replays); 5 picks per side
with 'banned' (removed by the opponent) and 'leader'. Same match in both files is dropped by team signature.
Per match, for each side (own 4 fielded / own 5 picked vs the opponent's 4 / 5), with rta_local.policy.DraftPolicy:
  data_pick     sum over own 4 of meta_stats pick_delta (30k-match Guardian+ stats: base, popularity, vs, synergy)
  matchup       DraftPolicy.matchup_value(enemy threat counts of opp 4, answers of own 4)
  coverage_gap  -(sum of uncovered threat pressure, design 28 coverage(opp 4, own 4))   (higher = fewer gaps)
  ban_engine    the side's ban equals the engine's ban for its position (ban(opp 5, own 5))
  ban_danger    danger rank of the monster this side banned among the opponent's 5 (1 = most dangerous) -> -rank
  speed_lead    the side's leader has an attack-speed lead
  dealers/healers/revivers/cleansers  counts in own 4 (target-roles.json, kit answers)
Reported: pairs, share of matches where the winner's value is higher (ties dropped) with a sign-test z,
mean winner - loser difference with a bootstrap 95% interval. Half of the matches (hash) are held back:
'--fold=0' / '--fold=1' evaluates one half only (to confirm a finding chosen on the other half).
Output: stdout + data-runtime/replay-draft-winner.json
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/replay_draft_winner.py [--fold=0|1]
"""
import hashlib
import json
import math
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rta_local.policy import DraftPolicy  # noqa: E402
from rta_local.threat import base_danger  # noqa: E402
from rta_local.match_review import threat_adj  # noqa: E402
from swmanager.skill_catalog import SkillPlanner  # noqa: E402

FOLD = next((int(a.split('=')[1]) for a in sys.argv if a.startswith('--fold=')), None)
ROLES = json.loads((ROOT / 'data-reference/target-roles.json').read_text(encoding='utf8'))['monsters']
KB = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']


def load():
    seen, out = set(), []
    for name in ('replay-drafts.jsonl', 'replay-focus.jsonl'):
        for l in (ROOT / 'data-runtime' / name).read_text(encoding='utf8').splitlines():
            if not l.strip():
                continue
            r = json.loads(l)
            if r.get('left_result') not in ('win', 'lose'):
                continue
            if any(sum(1 for p in r[s] if p.get('cid')) < 5 for s in ('left', 'right')):
                continue
            sig = (tuple(sorted(p['cid'] for p in r['left'])), tuple(sorted(p['cid'] for p in r['right'])),
                   r['left_result'])
            if r['key'] in seen or sig in seen:
                continue
            seen.add(r['key']); seen.add(sig)
            out.append(r)
    return out


def fold_of(key):
    return int(hashlib.md5(key.encode()).hexdigest(), 16) % 2


def danger(c):
    return base_danger(c) + threat_adj(c)


def speed_lead(c):
    return '공격속도' in ((KB.get(str(c)) or {}).get('leader_ko') or '')


def side_values(policy, stats, own5, opp5, own_leader):
    own4 = [p['cid'] for p in own5 if not p.get('banned')]
    opp4 = [p['cid'] for p in opp5 if not p.get('banned')]
    v = {}
    v['data_pick'] = sum(stats.pick_delta(x, [o for o in own4 if o != x], opp4) for x in own4)
    counts = policy.enemy_counts(opp4)
    answers = {a for x in own4 if x in policy.own for a in policy.own[x].answers}
    v['matchup'] = policy.matchup_value(counts, answers)
    cov = policy.coverage(opp4, own4)
    v['coverage_gap'] = -sum(c['gap'] for c in cov.values())
    banned = next((p['cid'] for p in opp5 if p.get('banned')), None)
    if banned:
        slots = [p['cid'] for p in opp5]
        try:
            choice = policy.ban(slots, {}, own=[p['cid'] for p in own5])
            v['ban_engine'] = float(choice == banned)
        except Exception:
            pass
        ranked = sorted(slots, key=lambda c: -danger(c))
        v['ban_danger'] = -(ranked.index(banned) + 1)
    if own_leader:
        v['speed_lead'] = float(speed_lead(own_leader))
    roles = [set((ROLES.get(str(x)) or {}).get('roles') or []) for x in own4]
    v['dealers'] = sum('dealer' in r for r in roles)
    v['healers'] = sum('healer' in r for r in roles)
    v['revivers'] = sum('reviver' in r for r in roles)
    v['cleansers'] = sum(1 for x in own4 if x in policy.own and policy.own[x].answers & {'team_cleanse'})
    v['danger_sum'] = sum(danger(x) for x in own4)
    return v


def main():
    planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
    policy = DraftPolicy(planner)
    stats = policy.stats_for(None)
    rows = load()
    if FOLD is not None:
        rows = [r for r in rows if fold_of(r['key']) == FOLD]
    pairs = {}
    for r in rows:
        win_side = 'left' if r['left_result'] == 'win' else 'right'
        lose_side = 'right' if win_side == 'left' else 'left'
        lead = {s: next((p['cid'] for p in r[s] if p.get('leader') and not p.get('banned')), None) for s in ('left', 'right')}
        try:
            w = side_values(policy, stats, r[win_side], r[lose_side], lead[win_side])
            l = side_values(policy, stats, r[lose_side], r[win_side], lead[lose_side])
        except Exception as e:  # an unknown monster id
            print('skip', r['key'], e)
            continue
        for k in set(w) & set(l):
            pairs.setdefault(k, []).append((w[k], l[k]))
    rng = random.Random(5)
    out = []
    print('matches', len(rows), '' if FOLD is None else '(fold %d)' % FOLD)
    print('%-13s %6s %8s %6s %9s %18s %9s %9s' % ('feature', 'pairs', 'win>lose', 'z', 'mean diff', '95% CI', 'win avg', 'lose avg'))
    for k in sorted(pairs):
        p = pairs[k]
        gt = sum(1 for a, b in p if a > b); lt = sum(1 for a, b in p if a < b)
        share = gt / (gt + lt) if gt + lt else .5
        z = (gt - lt) / math.sqrt(gt + lt) if gt + lt else 0.0
        d = [a - b for a, b in p]
        boots = sorted(sum(d[rng.randrange(len(d))] for _ in d) / len(d) for _ in range(1000))
        row = {'feature': k, 'pairs': len(p), 'winner_higher': round(share, 3), 'z': round(z, 2),
               'mean_diff': round(sum(d) / len(d), 3), 'ci95': [round(boots[24], 3), round(boots[974], 3)],
               'win_avg': round(sum(a for a, _ in p) / len(p), 3), 'lose_avg': round(sum(b for _, b in p) / len(p), 3)}
        out.append(row)
        print('%-13s %6d %8.3f %6.2f %+9.3f   [%+.3f, %+.3f] %9.3f %9.3f %s' % (
            k, row['pairs'], share, z, row['mean_diff'], row['ci95'][0], row['ci95'][1], row['win_avg'],
            row['lose_avg'], '*' if abs(z) >= 2 else ''))
    path = ROOT / 'data-runtime/replay-draft-winner.json'
    data = json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
    data['all' if FOLD is None else 'fold%d' % FOLD] = {'built': time.strftime('%Y-%m-%d %H:%M'), 'matches': len(rows),
                                                         'rows': out}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf8')


if __name__ == '__main__':
    main()
