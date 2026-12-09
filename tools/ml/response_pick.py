"""Design 34 §7.12 P1/P2 (user 2026-12-03 14:0x): reply picks learned from the pick order of top-player replays.

"상대 픽 보고 꺼내는 몬스터는 보통 카운터 … 후보 1·2·3순위 중 가능한 높은 순위부터" and "적 CC 여러 마리인데 내 면역러가
하나면 밴당함 → 해제·면역 2마리 … 이 조합일 때 이걸 꺼내면 승률".

Data: data-runtime/ml/replays/*.json (빨1~3 replays) draft.order = [(pick_no, side, cid)] with first_won. Pick rounds
1 | 2·3 | 4·5 | 6·7 | 8·9 | 10: a pick in round r saw the opponent picks of earlier rounds (both picks of a round are
chosen together, so the uncertain order inside a round (design 34 §7.1) does not matter).

Tables (train matches only):
  pick count n[m] over all pick decisions
  reply  (e visible before the pick -> m picked): count, wins of the picking side
  partner (o already on our team -> m picked): count, wins
Scores for a candidate m at a decision (own picks so far, visible opponents):
  pop    log pick rate
  lift   sum over visible e of log(P(m | e visible) / P(m)) (shrunk) + 0.5 x the same over our earlier picks
  rwd    sum over visible e of the shrunk win delta of 'm picked after e was visible'
Evaluations (time split: oldest 75% train, newest 25% test; --folds adds 5 hash folds):
  1 imitation: rank of the winner's (and loser's) actual pick among the 120 most picked monsters still free
  2 winner vs loser: per side the sum of its picks' scores; share of test matches where the winner is higher (sign
    test z) and AUC of a logistic fitted on train side-differences: Lucksack data_pick alone vs + reply terms
  3 P2: enemy hard-CC sources >= 2 -> our immunity/cleanse providers 1 vs 2+: ban rate of a sole provider, win rate,
    how often top players field 2+ (vs when the enemy has <= 1)
Usage: .venv/Scripts/python.exe -X utf8 tools/ml/response_pick.py [--folds] [--curve] [--cc=N] [--own] [--write] [--engine] | --cycle
  --cycle   (every learning cycle) write the table + append one accuracy row to data-runtime/ml/response-pick.jsonl
  --write   data-reference/replay-response-pick.json (tables from ALL matches, for rta_local.policy)
            + data-reference/replay-first-pick.json (first picker's pick 1 only, design 34 §7.16; also in --cycle)
  --first-pick  only the opener table
  --engine  also rank with the full live draft engine (DraftPolicy.pick_order, account2) in evaluation 1 (slow)
Output: stdout + data-runtime/ml/response-pick-eval.json
"""
import ctypes
import glob
import hashlib
import json
import math
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
RT = ROOT / 'data-runtime'
ROUND = {1: 1, 2: 2, 3: 2, 4: 3, 5: 3, 6: 4, 7: 4, 8: 5, 9: 5, 10: 6}
K_REPLY = 20.0      # pseudo-picks toward the overall pick rate
K_WIN = 20.0        # pseudo-games toward 50%
MIN_PAIR = 3        # pairs written to the reference file
POOL = 120
ANSWERS = {'team_immunity', 'team_cleanse'}


def low_priority():
    try:
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
    except Exception:
        pass


def load():
    out, seen = [], set()
    for f in glob.glob(str(RT / 'ml' / 'replays' / '*.json')):
        try:
            r = json.loads(Path(f).read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        d = r.get('draft') or {}
        # 2026-12-03 16:1x (설계 34 §7.13 B): 픽 화면 순서가 가정과 다른 녹화(tools/ml/pick_order.py)는 드래프트를 쓰지 않음
        if (r.get('pick_check') or {}).get('status') == 'order_bad':
            continue
        order = d.get('order') or []
        if len(order) != 10 or d.get('first_won') not in (True, False) or not all(c for _, _, c in order):
            continue
        sides = {s: [p for p in d.get(s, []) if p.get('cid')] for s in ('first', 'second')}
        if any(len(v) != 5 for v in sides.values()):
            continue
        sig = (tuple(sorted(p['cid'] for p in sides['first'])), tuple(sorted(p['cid'] for p in sides['second'])),
               d['first_won'])
        if r['key'] in seen or sig in seen:          # two collectors may record the same match
            continue
        seen.add(r['key']); seen.add(sig)
        out.append({'key': r['key'], 'at': r.get('at') or '', 'first': sides['first'], 'second': sides['second'],
                    'first_won': d['first_won'], 'by': r.get('by')})
    out.sort(key=lambda m: (m['at'], m['key']))
    return out


def decisions(m):
    """(side, round, cid, own_before, visible_opponents, won) for every pick of both sides."""
    for s, o in (('first', 'second'), ('second', 'first')):
        won = (s == 'first') == m['first_won']
        for p in m[s]:
            r = ROUND[p['pick_no']]
            own = tuple(q['cid'] for q in m[s] if ROUND[q['pick_no']] < r)
            vis = tuple(q['cid'] for q in m[o] if ROUND[q['pick_no']] < r)
            yield s, r, p['cid'], own, vis, won


class Tables:
    def __init__(self, matches):
        self.n = Counter(); self.d = 0
        self.re_n = Counter(); self.re = defaultdict(Counter); self.re_w = defaultdict(Counter)
        self.pa_n = Counter(); self.pa = defaultdict(Counter); self.pa_w = defaultdict(Counter)
        for m in matches:
            for _, _, c, own, vis, won in decisions(m):
                self.n[c] += 1; self.d += 1
                for e in vis:
                    self.re_n[e] += 1; self.re[e][c] += 1; self.re_w[e][c] += won
                for o in own:
                    self.pa_n[o] += 1; self.pa[o][c] += 1; self.pa_w[o][c] += won

    def p(self, m):
        return (self.n[m] + .5) / (self.d + 1.0)

    def pop(self, m):
        return math.log(self.p(m))

    def _lift(self, cnt, tot, m):
        base = self.p(m)
        return math.log((cnt + K_REPLY * base) / (tot + K_REPLY) / base)

    def lift(self, m, own, vis):
        v = sum(self._lift(self.re[e][m], self.re_n[e], m) for e in vis)
        return v + .5 * sum(self._lift(self.pa[o][m], self.pa_n[o], m) for o in own)

    def rwd(self, m, own, vis):
        v = 0.0
        for e in vis:
            n = self.re[e][m]
            v += (self.re_w[e][m] - .5 * n) / (n + K_WIN)
        return v

    def dump(self):
        def pairs(tot, cnt, win):
            return {e: {m: [cnt[e][m], win[e][m]] for m in cnt[e] if cnt[e][m] >= MIN_PAIR} for e in cnt if tot[e]}
        return {'decisions': self.d, 'picks': dict(self.n),
                'reply_seen': dict(self.re_n), 'reply': {e: v for e, v in pairs(self.re_n, self.re, self.re_w).items() if v},
                'partner_seen': dict(self.pa_n),
                'partner': {e: v for e, v in pairs(self.pa_n, self.pa, self.pa_w).items() if v}}


def lucksack():
    from rta_local.meta_stats import account_stats
    return account_stats('account2')


def ban_options(team):
    """Possible 4-monster line-ups of a team. 2026-12-03 16:1x (design 34 §7.13 A5): the 11-29 popup-only collector
    (replay-drafts.jsonl) flagged 0 or 2+ bans in 244 of 1,150 matches (darkened-tile test) -> every possible ban
    (each of the 5 when none is flagged, each flagged one when several) instead of a wrong line-up."""
    flagged = [i for i, p in enumerate(team) if p.get('banned')]
    if len(flagged) == 1 or len(team) != 5:
        return [[p['cid'] for p in team if not p.get('banned')]]
    return [[p['cid'] for j, p in enumerate(team) if j != i] for i in (flagged or range(5))]


def data_pick(stats, own5, opp5):
    vals = [sum(stats.pick_delta(x, [o for o in own4 if o != x], opp4) for x in own4)
            for own4 in ban_options(own5) for opp4 in ban_options(opp5)]
    return sum(vals) / len(vals)


def side_scores(T, stats, m, s):
    o = 'second' if s == 'first' else 'first'
    lift = rwd = vis_vs = 0.0
    for side, r, c, own, vis, won in decisions(m):
        if side != s:
            continue
        lift += T.lift(c, own, vis)
        rwd += T.rwd(c, own, vis)
        vis_vs += sum(stats.vs(c, e) for e in vis)
    return {'data_pick': data_pick(stats, m[s], m[o]), 'reply_lift': lift, 'reply_win': rwd, 'visible_vs': vis_vs}


def auc(scores, labels):
    pos = [s for s, l in zip(scores, labels) if l]; neg = [s for s, l in zip(scores, labels) if not l]
    if not pos or not neg:
        return None
    wins = sum((p > q) + .5 * (p == q) for p in pos for q in neg)
    return wins / (len(pos) * len(neg))


def logistic(X, y, steps=3000, lr=.1, l2=1e-3):
    import numpy as np
    X = np.asarray(X, float); y = np.asarray(y, float)
    mu, sd = X.mean(0), X.std(0) + 1e-9
    Z = np.c_[np.ones(len(X)), (X - mu) / sd]
    w = np.zeros(Z.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-Z @ w))
        w -= lr * (Z.T @ (p - y) / len(y) + l2 * np.r_[0, w[1:]])
    return lambda A: 1 / (1 + np.exp(-np.c_[np.ones(len(A)), (np.asarray(A, float) - mu) / sd] @ w))


FEATURE_SETS = {'data_pick': ['data_pick'], 'visible_vs': ['visible_vs'],
                'reply_lift': ['reply_lift'], 'reply_win': ['reply_win'],
                'data_pick+reply_win': ['data_pick', 'reply_win'],
                'data_pick+reply_lift+reply_win': ['data_pick', 'reply_lift', 'reply_win'],
                'all4': ['data_pick', 'visible_vs', 'reply_lift', 'reply_win']}


def eval_winner(train, test, stats):
    def rows(ms, T):
        out = []
        for m in ms:
            a, b = side_scores(T, stats, m, 'first'), side_scores(T, stats, m, 'second')
            out.append(({k: a[k] - b[k] for k in a}, m['first_won'], a, b))
        return out
    T = Tables(train)
    # train rows are scored with out-of-fold tables (a table that saw the match overrates its reply terms)
    tr = []
    for f in range(5):
        tr += rows([m for m in train if fold(m['key']) == f], Tables([m for m in train if fold(m['key']) != f]))
    te = rows(test, T)
    res = {'train': len(train), 'test': len(test), 'paired': {}, 'auc': {}}
    for k in ('data_pick', 'visible_vs', 'reply_lift', 'reply_win'):
        gt = lt = 0
        for _, fw, a, b in te:
            w, l = (a, b) if fw else (b, a)
            gt += w[k] > l[k]; lt += w[k] < l[k]
        res['paired'][k] = {'winner_higher': round(gt / max(1, gt + lt), 3),
                            'z': round((gt - lt) / math.sqrt(max(1, gt + lt)), 2), 'pairs': gt + lt}
    for name, keys in FEATURE_SETS.items():
        f = logistic([[d[k] for k in keys] for d, *_ in tr], [fw for _, fw, *_ in tr])
        p = f([[d[k] for k in keys] for d, *_ in te])
        res['auc'][name] = round(auc(list(p), [fw for _, fw, *_ in te]), 4)
    return res


def eval_imitation(train, test, engine=None, limit=None):
    T = Tables(train)
    pool = [c for c, _ in T.n.most_common(POOL)]
    stats = lucksack()
    ranks = {k: {'win': [], 'lose': []} for k in ('pop', 'reply', 'lucksack_data') + (('engine',) if engine else ())}
    covered = Counter()
    for m in (test[:limit] if limit else test):
        for side, r, c, own, vis, won in decisions(m):
            covered['all'] += 1
            if c not in pool:
                continue
            covered['in_pool'] += 1
            seen = set(own) | set(vis)
            # free = pool minus monsters already on the board before this round (the true pick is kept)
            cands = [x for x in pool if x not in seen]
            sc = {'pop': {x: T.pop(x) for x in cands},
                  'reply': {x: T.pop(x) + T.lift(x, own, vis) for x in cands},
                  'lucksack_data': {x: 2.5 * stats.pick_delta(x, own, vis) + 8 * sum(stats.vs(x, e) for e in vis)
                                    + 13 * sum(stats.synergy(x, o) for o in own) for x in cands}}
            if engine:
                order = engine.pick_order(cands, list(own), account='account2', opponents=list(vis), picks_left=1)
                sc['engine'] = {x: -i for i, x in enumerate(order)}
            for k, v in sc.items():
                ranked = sorted(cands, key=lambda x: -v.get(x, -1e9))
                ranks[k]['win' if won else 'lose'].append(ranked.index(c) + 1 if c in ranked else POOL)
    out = {'decisions': covered['all'], 'in_pool': covered['in_pool'], 'pool': POOL}
    for k, v in ranks.items():
        out[k] = {}
        for who, rs in v.items():
            if rs:
                out[k][who] = {'top1': round(sum(r <= 1 for r in rs) / len(rs), 3),
                               'top3': round(sum(r <= 3 for r in rs) / len(rs), 3),
                               'top5': round(sum(r <= 5 for r in rs) / len(rs), 3),
                               'mrr': round(sum(1 / r for r in rs) / len(rs), 3), 'n': len(rs)}
    return out


def eval_redundancy(matches, policy):
    """P2. Our hard-CC answer providers (immunity/cleanse) against an enemy with >= 2 hard-CC sources."""
    def lockouts(team):
        return sum(1 for p in team if p['cid'] in policy.enemy and 'lockout' in policy.enemy[p['cid']].threats)

    def providers(team):
        return [p for p in team if p['cid'] in policy.own and policy.own[p['cid']].answers & ANSWERS]
    rows = []
    for m in matches:
        for s, o in (('first', 'second'), ('second', 'first')):
            won = (s == 'first') == m['first_won']
            prov = providers(m[s])
            banned = next((p for p in m[s] if p.get('banned')), None)
            rows.append({'cc': lockouts(m[o]), 'prov': len(prov), 'won': won,
                         'prov_banned': bool(banned and banned in prov),
                         'left': len(prov) - bool(banned and banned in prov)})

    def rate(rs, key):
        return (round(sum(r[key] for r in rs) / len(rs), 3), len(rs)) if rs else (None, 0)
    cc_min = next((int(a.split('=')[1]) for a in sys.argv if a.startswith('--cc=')), 2)
    hi = [r for r in rows if r['cc'] >= cc_min]; lo = [r for r in rows if r['cc'] < cc_min]
    out = {'sides': len(rows), 'cc_min': cc_min, 'enemy_cc>=min': len(hi),
           'enemy_cc_hist': dict(sorted(Counter(r['cc'] for r in rows).items()))}
    for name, rs in (('cc>=2', hi), ('cc<=1', lo)):
        out[name] = {'providers': dict(Counter(min(r['prov'], 3) for r in rs)),
                     'field_2plus': round(sum(r['prov'] >= 2 for r in rs) / max(1, len(rs)), 3)}
    for k in (1, 2):
        sel = [r for r in hi if (r['prov'] == k if k == 1 else r['prov'] >= 2)]
        out['cc>=2 prov=%s' % ('1' if k == 1 else '2+')] = {
            'win': rate(sel, 'won'), 'a_provider_banned': rate(sel, 'prov_banned'),
            'expected_if_random': round((1 if k == 1 else 2.3) / 5, 2)}
    for k in (0, 1, 2):
        sel = [r for r in hi if (r['left'] == k if k < 2 else r['left'] >= 2)]
        out['cc>=2 after ban left=%s' % (k if k < 2 else '2+')] = {'win': rate(sel, 'won')}
    sel0 = [r for r in hi if r['prov'] == 0]
    out['cc>=2 prov=0'] = {'win': rate(sel0, 'won')}
    return out


def eval_own(policy, cc_min):
    """Our own matches (world-arena-evidence): how often the engine left 0 immunity/cleanse providers after the ban
    against cc_min+ hard-CC sources. Frequencies for every account (engine behaviour); win rates for the outcome
    account only (user 2026-11-25: 승패 학습은 옥절만)."""
    import importlib.util
    from rta_local.weights import outcome_accounts
    spec = importlib.util.spec_from_file_location('analyze_world_arena', ROOT / 'tools/analyze_world_arena.py')
    tool = importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)
    _, matches = tool.main()
    out = {}
    for m in matches:
        own = [c for c in m.get('own') or [] if c]
        opp = list((m.get('opp_ids') or {}).values())
        if len(own) != 5 or len(opp) < 4 or m.get('result') not in ('win', 'lose'):
            continue
        cc = sum(1 for c in opp if c in policy.enemy and 'lockout' in policy.enemy[c].threats)
        prov = [c for c in own if c in policy.own and policy.own[c].answers & ANSWERS]
        left = len(prov) - (m.get('banned_ours') in prov)
        a = m.get('account') or '?'
        row = out.setdefault(a, {'matches': 0, 'cc>=min': 0, 'prov': Counter(), 'left': Counter(),
                                 'win': defaultdict(lambda: [0, 0]), 'day_from': m.get('day'), 'day_to': m.get('day')})
        row['matches'] += 1
        if m.get('day'):
            row['day_from'] = min(row['day_from'] or m['day'], m['day']); row['day_to'] = max(row['day_to'] or m['day'], m['day'])
        if cc >= cc_min:
            row['cc>=min'] += 1; row['prov'][min(len(prov), 3)] += 1; row['left'][min(left, 2)] += 1
            if a in outcome_accounts():
                w = row['win']['left=%d' % min(left, 2)]; w[0] += m['result'] == 'win'; w[1] += 1
    for a, row in out.items():
        row['prov'] = dict(sorted(row['prov'].items())); row['left'] = dict(sorted(row['left'].items()))
        row['win'] = {k: '%d/%d' % tuple(v) for k, v in sorted(row['win'].items())}
    return out


ELEMENT_KO = {'Fire': '불', 'Water': '물', 'Wind': '풍', 'Light': '빛', 'Dark': '암'}


def names():
    """2026-12-03 15:1x (사용자 '암슈타르크·물선인'): 같은 이름의 다른 속성(슈타르크 35913 풍 / 35915 암)이 탭에서 구분되지
    않았음 → 속성을 앞에 붙임(암슈타르크, 풍손행자)."""
    kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']

    def nm(c):
        m = kb.get(str(c)) or {}
        return ELEMENT_KO.get(m.get('element'), '') + (m.get('name_ko') or m.get('name') or str(c))
    return nm


def summary(ms, T, top=8, min_games=12):
    """For the manager tab: the most common first picks -> the second picker's round-2 replies (picks 2·3) with games
    and wins of the replying side, best 2 (replying side won more than half) / worst 2 (less than half) by shrunk win
    rate; plus the best-sampled reply pairs overall.
    2026-12-03 14:49: the worst column listed replies above 50% (에레시온 → 우사 7/12) and the third best overflowed the
    column — split by side of 50% and two each."""
    nm = names()
    first, first_w = Counter(), Counter()
    rep, rep_w = defaultdict(Counter), defaultdict(Counter)
    for m in ms:
        a = next(p['cid'] for p in m['first'] if p['pick_no'] == 1)
        first[a] += 1; first_w[a] += m['first_won']
        for p in m['second']:
            if p['pick_no'] in (2, 3):
                rep[a][p['cid']] += 1; rep_w[a][p['cid']] += (not m['first_won'])
    rows = []
    for a, n in first.most_common(top):
        cand = sorted(((rep_w[a][b] + .5 * K_WIN) / (k + K_WIN), b, k, rep_w[a][b])
                      for b, k in rep[a].items() if k >= min_games)
        cell = lambda t: {'cid': t[1], 'name': nm(t[1]), 'games': t[2], 'wins': t[3]}
        good = [t for t in cand if 2 * t[3] > t[2]]
        bad = [t for t in cand if 2 * t[3] < t[2]]
        rows.append({'cid': a, 'name': nm(a), 'games': n, 'first_wins': first_w[a],
                     'best': [cell(t) for t in reversed(good[-2:])],
                     'worst': [cell(t) for t in bad[:2]]})
    pairs = []
    for e in T.re:
        for b, k in T.re[e].items():
            if k >= 30:
                pairs.append(((T.re_w[e][b] - .5 * k) / (k + K_WIN), e, b, k, T.re_w[e][b]))
    pairs.sort(reverse=True)
    reliable = [{'vs': nm(e), 'pick': nm(b), 'games': k, 'wins': w} for _, e, b, k, w in pairs[:8]]
    return {'first_reply': rows, 'reliable_replies': reliable}


def pair_counts(T):
    sizes = Counter()
    for e in T.re:
        for k in T.re[e].values():
            sizes['50+' if k >= 50 else '20+' if k >= 20 else 'small'] += 1
    return {'pairs_50': sizes['50+'], 'pairs_20': sizes['20+'] + sizes['50+'], 'pairs_all': sum(sizes.values())}


def fold(key, k=5):
    return int(hashlib.md5(key.encode()).hexdigest(), 16) % k


def backfill(ms, sizes=(500, 800, 1100, 1400, 1700, 2000, 2300)):
    """--backfill: the same accuracy row for the replays that existed earlier (oldest N matches in time order), so the
    tab's trend starts with real points; rows carry 'backfill': true and the time of their newest match."""
    path = RT / 'ml' / 'response-pick.jsonl'
    old = [json.loads(l) for l in path.read_text(encoding='utf8').splitlines() if l.strip()] if path.exists() else []
    old = [r for r in old if not r.get('backfill')]
    rows = []
    for n in sizes:
        if n < len(ms):
            r = cycle_log(ms[:n], write=False)
            r.update(at=ms[n - 1]['at'], backfill=True)
            rows.append(r)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in sorted(rows + old, key=lambda r: r['matches'])),
                   encoding='utf8')
    tmp.replace(path)


def data_check():
    """설계 34 §7.13 데이터 검증 수치(학습 회차마다 탭에 표시): 픽 순서 확인(tools/ml/pick_order.py),
    속성 다시 읽기(tools/ml/replay_reread.py), 학습에서 뺀 판"""
    c = Counter()
    for f in glob.glob(str(RT / 'ml' / 'replays' / '*.json')):
        try:
            st = (json.loads(Path(f).read_text(encoding='utf8')).get('pick_check') or {}).get('status')
        except (OSError, ValueError):
            continue
        if st:
            c['pick_' + st] += 1
    out = {k: c[k] for k in ('pick_ok', 'pick_order_bad', 'pick_unknown')}
    try:
        sys.path.insert(0, str(ROOT / 'tools' / 'ml'))
        import replay_reread as rr
        s = rr.summary()
        out.update(reread_checked=s['checked'], reread_fixed_slots=s['slot_fixes'], excluded=len(rr.excluded_keys()),
                   reread_status=s['status'])
    except Exception as exc:
        out['reread_error'] = str(exc)[:200]
    return out


def cycle_log(ms, write=True):
    """--log (every learning cycle, tools/ml/loop.py): is the reply table getting more accurate as replays accumulate?
    5-fold winner AUC with Lucksack data alone vs + reply win rates, imitation top-5 on the newest 25%, pair counts."""
    stats = lucksack()
    saved = dict(FEATURE_SETS)
    FEATURE_SETS.clear(); FEATURE_SETS.update({'data_pick': ['data_pick'], 'data_pick+reply_win': ['data_pick', 'reply_win']})
    try:
        aucs = defaultdict(list)
        for f in range(5):
            r = eval_winner([m for m in ms if fold(m['key']) != f], [m for m in ms if fold(m['key']) == f], stats)
            for k, v in r['auc'].items():
                aucs[k].append(v)
    finally:
        FEATURE_SETS.clear(); FEATURE_SETS.update(saved)
    cut = int(len(ms) * .75)
    im = eval_imitation(ms[:cut], ms[cut:])
    row = {'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'matches': len(ms), **pair_counts(Tables(ms)),
           'auc_data': round(float(sum(aucs['data_pick']) / 5), 4),
           'auc_reply': round(float(sum(aucs['data_pick+reply_win']) / 5), 4),
           'imitation_top5': im['reply']['win']['top5'], 'imitation_top5_pop': im['pop']['win']['top5'],
           'check': data_check()}
    if write:
        with open(RT / 'ml' / 'response-pick.jsonl', 'a', encoding='utf8') as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + '\n')
    print('cycle log', row)
    return row


def write_table(ms):
    out = ROOT / 'data-reference' / 'replay-response-pick.json'
    T = Tables(ms)
    data = dict(T.dump(), built=time.strftime('%Y-%m-%d %H:%M'), matches=len(ms), k_reply=K_REPLY, k_win=K_WIN,
                doc='design 34 §7.12 P1 (tools/ml/response_pick.py); reply[e][m] = [games, wins] of m picked after '
                    'e was visible', summary=summary(ms, T), **pair_counts(T))
    tmp = out.with_suffix('.tmp'); tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8'); tmp.replace(out)
    print('wrote', out, out.stat().st_size, 'bytes')


def first_pick_rows(ms):
    """2026-12-03 23:4x (design 34 §7.16 F1): the TRUE opener = the first picker's pick 1 (round 1, nothing visible).
    The old builder (tools/claude/build_replay_first_pick.py, ban-screen slot 0 of BOTH teams) also counted the second
    picker's first pick, which is a reply to the opener (물차우 52 / 풍소니아 49 'first picks' there, 0 / 1 here).
    {cid: [first_picks, first_pick_wins, appearances]} — same shape rta_local.policy.replay_first_pick reads."""
    n, w, seen = Counter(), Counter(), Counter()
    games = 0
    for m in ms:
        p1 = [p['cid'] for p in m['first'] if p['pick_no'] == 1]
        if len(p1) != 1:
            continue
        games += 1
        n[p1[0]] += 1
        w[p1[0]] += bool(m['first_won'])
        for s in ('first', 'second'):
            for p in m[s]:
                seen[p['cid']] += 1
    return games, {c: [n[c], w[c], seen[c]] for c in seen}


def write_first_pick(ms):
    out = ROOT / 'data-reference' / 'replay-first-pick.json'
    games, rows = first_pick_rows(ms)
    if games < 500:            # a broken load must not replace the live opener table with a thin one
        print('first-pick table kept: only %d matches' % games)
        return
    data = {'built': time.strftime('%Y-%m-%d %H:%M'), 'matches': games, 'teams': games,
            'source': 'data-runtime/ml/replays (빨1~3 리플레이 픽 순서, 선픽 쪽 1픽만; tools/ml/response_pick.py)',
            'first_pick': rows}
    tmp = out.with_suffix('.tmp'); tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8'); tmp.replace(out)
    print('wrote', out, games, 'matches')


def main():
    low_priority()
    t0 = time.time()
    ms = load()
    if '--backfill' in sys.argv:
        backfill(ms)
        print('done %.0fs' % (time.time() - t0))
        return
    if '--first-pick' in sys.argv:     # design 34 §7.16: opener table only
        write_first_pick(ms)
        return
    if '--cycle' in sys.argv:          # tools/ml/loop.py: table + accuracy row only
        write_table(ms)
        write_first_pick(ms)           # design 34 §7.16 F2: the opener table follows the collected replays too
        cycle_log(ms)
        print('done %.0fs' % (time.time() - t0))
        return
    cut = int(len(ms) * .75)
    train, test = ms[:cut], ms[cut:]
    print('matches', len(ms), 'train', len(train), test and 'test %d (%s ~ %s)' % (len(test), test[0]['at'], test[-1]['at']))
    stats = lucksack()
    res = {'run_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'matches': len(ms)}
    from rta_local.policy import DraftPolicy
    from swmanager.skill_catalog import SkillPlanner
    policy = DraftPolicy(SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json'))   # P2 kits; --engine ranks
    engine = policy if '--engine' in sys.argv else None
    res['imitation'] = eval_imitation(train, test, engine, limit=250 if engine else None)
    print('imitation', json.dumps(res['imitation'], ensure_ascii=False))
    res['winner'] = eval_winner(train, test, stats)
    print('winner', json.dumps(res['winner'], ensure_ascii=False))
    if '--folds' in sys.argv:
        res['folds'] = []
        for f in range(5):
            tr = [m for m in ms if fold(m['key']) != f]; te = [m for m in ms if fold(m['key']) == f]
            res['folds'].append(eval_winner(tr, te, stats))
        agg = defaultdict(list)
        for r in res['folds']:
            for k, v in r['auc'].items():
                agg[k].append(v)
        res['folds_auc'] = {k: round(sum(v) / len(v), 4) for k, v in agg.items()}
        print('5-fold auc', json.dumps(res['folds_auc'], ensure_ascii=False))
    if '--curve' in sys.argv:
        # does the reply signal grow with more watched replays? same test, random 25/50/75/100% of train
        res['curve'] = []
        for share in (.25, .5, .75, 1.0):
            for seed in range(3 if share < 1 else 1):
                sub = random.Random(seed).sample(train, int(len(train) * share))
                sub.sort(key=lambda m: (m['at'], m['key']))
                r = eval_winner(sub, test, stats)
                res['curve'].append({'share': share, 'seed': seed, 'train': len(sub), 'auc': r['auc'],
                                     'paired': {k: v['winner_higher'] for k, v in r['paired'].items()}})
                print('curve', share, seed, r['auc']['reply_win'], r['paired']['reply_win']['winner_higher'],
                      r['auc']['data_pick+reply_win'])
    res['redundancy'] = eval_redundancy(ms, policy)
    print('redundancy', json.dumps(res['redundancy'], ensure_ascii=False))
    if '--own' in sys.argv:
        res['own'] = eval_own(policy, res['redundancy']['cc_min'])
        print('own', json.dumps(res['own'], ensure_ascii=False))
    (RT / 'ml' / 'response-pick-eval.json').write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf8')
    if '--write' in sys.argv:
        write_table(ms)
        write_first_pick(ms)
    print('done %.0fs' % (time.time() - t0))


if __name__ == '__main__':
    main()
