"""What do the WINNERS of top-player replays decide differently from the losers? (2026-11-30 16:50)

User 2026-11-30: 분석 데이터가 양질인지, 부족한 점 개선 → "Yes, start". Imitating every top-player habit is not the goal:
winners and losers both pick the lowest-HP enemy 49% of the time. This compares the two sides of the SAME match
(paired, so the matchup cancels) and only in situations where a choice existed, so outcome effects (winners simply
have more low enemies) do not fake a signal.

Input: data-runtime/replay-focus.jsonl (layout_ok, left_result: bottom row = left player), replay-actions.jsonl
(analyze_replay_rec.py; AoE/passive actions are skipped as choices), replay-rec/<key>.jsonl (status icons per bar).
For each single-target active choice with >= 2 enemies alive, per side and match, the rate of:
  lowest_hp        picked the lowest-HP enemy
  focus            picked the side's current focus (most damage dealt in its previous 3 actions)
  top_danger       picked the highest static danger (base_danger + threat_adj)
  finish           an enemy <= 30% was alive -> picked one of those
  def_break        a defense-broken enemy was alive (and a plain one) -> picked a defense-broken one
  dealer / healer / reviver   such an enemy was alive with other roles -> picked it (target-roles.json)
  hurts_us         a reflect/counter enemy (status or kit) was alive with others -> picked it (lower = better?)
  protected        an invincible/defend enemy was alive with others -> picked it (wasted hit)
  cc_on_focus      a single hard CC landed on the side's current focus (vs another enemy)
  cc_top_danger    a single hard CC landed on the highest-danger free enemy
Paired difference winner - loser with a bootstrap 95% interval; '--early' keeps each side's first 6 choices only.
Output: stdout table + data-runtime/replay-winner-diff.json
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/replay_winner_diff.py [--early]
"""
import bisect
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rta_local.threat import base_danger  # noqa: E402
from rta_local.match_review import threat_adj  # noqa: E402
from rta_local.policy import kit_counter  # noqa: E402

EARLY = '--early' in sys.argv
HARD = {'stun', 'freeze', 'sleep'}
ROLES = json.loads((ROOT / 'data-reference/target-roles.json').read_text(encoding='utf8'))['monsters']
_D = {}


def danger(c):
    if c not in _D:
        _D[c] = base_danger(c) + threat_adj(c)
    return _D[c]


def roles(c):
    return set((ROLES.get(str(c)) or {}).get('roles') or [])


def load():
    recs = {}
    for l in (ROOT / 'data-runtime/replay-focus.jsonl').read_text(encoding='utf8').splitlines():
        if l.strip():
            r = json.loads(l)
            if r.get('layout_ok') and r.get('left_result') in ('win', 'lose'):
                recs[r['key']] = r
    acts = defaultdict(list)
    for l in (ROOT / 'data-runtime/replay-actions.jsonl').read_text(encoding='utf8').splitlines():
        if l.strip():
            a = json.loads(l)
            if a['key'] in recs:
                acts[a['key']].append(a)
    return recs, acts


def status_series(key, slots):
    """slot -> sorted [(t, buffs, debuffs)] from the recorder's 1 s status scans (empty when not listed)."""
    out = defaultdict(list)
    p = ROOT / 'data-runtime/replay-rec' / ('%s.jsonl' % key)
    if not p.exists():
        return out
    for l in p.read_text(encoding='utf8').splitlines():
        if '"status"' not in l:
            continue
        try:
            r = json.loads(l)
        except ValueError:
            continue
        seen = {}
        for s in r.get('status', []):
            side, x = s['bar'][0], s['bar'][1]
            best = min(((abs(v['x'] - x), k) for k, v in slots.items() if k.startswith(side) and v.get('cid')),
                       default=None)
            if best and best[0] <= 25:
                seen[best[1]] = (set(s.get('buffs') or []), set(s.get('debuffs') or []))
        for k in slots:
            b, d = seen.get(k, (set(), set()))
            out[k].append((r['t'], b, d))
    return out


def side_features(rec, actions):
    slots = {k: dict(v, x=float(v['x'])) for k, v in rec['slots'].items() if v.get('cid')}
    hp, span, slot_of_cid = {}, {}, {}
    for k, v in slots.items():
        h = v['hp'] if isinstance(v['hp'], list) else json.loads(v['hp'])
        if h:
            hp[v['cid']] = h
            span[v['cid']] = (h[0][0], h[-1][0], k.split(':')[0])
            slot_of_cid[v['cid']] = k
    st = status_series(rec['key'], slots)

    def hp_at(c, t):
        h = hp[c]
        i = bisect.bisect_right([p[0] for p in h], t) - 1
        return h[max(i, 0)][1]

    def status_at(c, t):
        s = st.get(slot_of_cid.get(c), [])
        i = bisect.bisect_right([p[0] for p in s], t) - 1
        if i < 0 or t - s[i][0] > 1.6:
            return set(), set()
        return s[i][1], s[i][2]

    feats = {'bottom': defaultdict(lambda: [0, 0]), 'top': defaultdict(lambda: [0, 0])}
    hist = defaultdict(list)
    n_choice = defaultdict(int)

    def mark(side, name, eligible, hit):
        if eligible:
            feats[side][name][0] += 1
            feats[side][name][1] += bool(hit)

    for a in sorted(actions, key=lambda a: a['t']):
        side = a['side']
        alive = [c for c, (t0, t1, s) in span.items() if s != side and t0 - 1 <= a['t'] <= t1 + 1]
        focus = defaultdict(float)
        for d in hist[side][-3:]:
            for c, v in d.items():
                focus[c] += v
        cur_focus = max(focus, key=focus.get) if focus else None
        # hard CC on one enemy
        hard = [c for c, effs in a['new_debuffs'].items() if set(effs) & HARD]
        if len(hard) == 1 and not a.get('passive') and len(alive) >= 2 and hard[0] in alive:
            free = [c for c in alive if not (status_at(c, a['t'] - .3)[1] & HARD)]
            mark(side, 'cc_on_focus', cur_focus in alive, hard[0] == cur_focus)
            if len(free) >= 2:
                mark(side, 'cc_top_danger', True, hard[0] == max(free, key=danger))
        choice = (len(a['damage']) == 1 and not a.get('aoe') and not a.get('passive') and len(alive) >= 2
                  and next(iter(a['damage'])) in alive)
        if choice and not (EARLY and n_choice[side] >= 6):
            n_choice[side] += 1
            t = next(iter(a['damage']))
            tt = a['t'] - .3
            h = {c: hp_at(c, tt) for c in alive}
            s = {c: status_at(c, tt) for c in alive}
            mark(side, 'lowest_hp', True, t == min(alive, key=h.get))
            mark(side, 'focus', cur_focus in alive, t == cur_focus)
            mark(side, 'top_danger', True, t == max(alive, key=danger))
            low = [c for c in alive if h[c] <= .30]
            mark(side, 'finish', low and len(low) < len(alive), t in low)
            brk = [c for c in alive if s[c][1] & {'defense_break'}]
            mark(side, 'def_break', brk and len(brk) < len(alive), t in brk)
            for role in ('dealer', 'healer', 'reviver'):
                r = [c for c in alive if role in roles(c)]
                mark(side, role, r and len(r) < len(alive), t in r)
            hurt = [c for c in alive if s[c][0] & {'reflect', 'counter', 'magic_reflect'} or kit_counter(c)]
            mark(side, 'hurts_us', hurt and len(hurt) < len(alive), t in hurt)
            prot = [c for c in alive if s[c][0] & {'invincible', 'defend'}]
            mark(side, 'protected', prot and len(prot) < len(alive), t in prot)
            # 2026-12-09 옥절 재계획 1: do top players avoid a shielded enemy when an unshielded one is alive?
            shd = [c for c in alive if s[c][0] & {'shield'} and not s[c][0] & {'invincible', 'defend'}]
            mark(side, 'shielded', shd and len(shd) < len(alive), t in shd)
            if shd and len(shd) < len(alive):
                mark(side, 'shielded_if_random', True, random.random() < len(shd) / len(alive))
        if a['damage']:
            hist[side].append(a['damage'])
    return feats


def main():
    recs, acts = load()
    pairs = defaultdict(list)          # feature -> [(winner rate, loser rate, w n, l n)]
    totals = defaultdict(lambda: {'win': [0, 0], 'lose': [0, 0]})
    for key, rec in recs.items():
        if key not in acts:
            continue
        f = side_features(rec, acts[key])
        win = 'bottom' if rec['left_result'] == 'win' else 'top'
        lose = 'top' if win == 'bottom' else 'bottom'
        for name in set(f[win]) | set(f[lose]):
            w, l = f[win].get(name, [0, 0]), f[lose].get(name, [0, 0])
            totals[name]['win'][0] += w[0]; totals[name]['win'][1] += w[1]
            totals[name]['lose'][0] += l[0]; totals[name]['lose'][1] += l[1]
            if w[0] and l[0]:
                pairs[name].append((w[1] / w[0], l[1] / l[0]))
    rng = random.Random(11)
    rows = []
    for name in sorted(totals):
        p = pairs[name]
        tw, tl = totals[name]['win'], totals[name]['lose']
        diff = sum(a - b for a, b in p) / len(p) if p else 0.0
        boots = []
        for _ in range(2000 if p else 0):
            s = [p[rng.randrange(len(p))] for _ in p]
            boots.append(sum(a - b for a, b in s) / len(s))
        boots.sort()
        lo, hi = (boots[49], boots[1949]) if boots else (0, 0)
        rows.append({'feature': name, 'win_rate': round(tw[1] / tw[0], 3) if tw[0] else None, 'win_n': tw[0],
                     'lose_rate': round(tl[1] / tl[0], 3) if tl[0] else None, 'lose_n': tl[0],
                     'paired_matches': len(p), 'paired_diff': round(diff, 3), 'ci95': [round(lo, 3), round(hi, 3)],
                     'significant': bool(boots) and (lo > 0 or hi < 0)})
    print('matches', len([k for k in recs if k in acts]), '(early: first 6 choices per side)' if EARLY else '')
    print('%-14s %7s %6s %7s %6s %6s %8s %16s' % ('feature', 'winner', 'n', 'loser', 'n', 'pairs', 'diff', '95% CI'))
    for r in rows:
        print('%-14s %7s %6d %7s %6d %6d %+8.3f   [%+.3f, %+.3f] %s' % (
            r['feature'], r['win_rate'], r['win_n'], r['lose_rate'], r['lose_n'], r['paired_matches'],
            r['paired_diff'], r['ci95'][0], r['ci95'][1], '*' if r['significant'] else ''))
    out = ROOT / 'data-runtime/replay-winner-diff.json'
    data = json.loads(out.read_text(encoding='utf8')) if out.exists() else {}
    data['early' if EARLY else 'all'] = {'built': time.strftime('%Y-%m-%d %H:%M'), 'rows': rows}
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf8')


if __name__ == '__main__':
    main()
