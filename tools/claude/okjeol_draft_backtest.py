"""옥절(account2) 드래프트 점수 시간 분리 백테스트 — 설계 33 오프라인 게이트(O3).

읽기 전용. 런타임 파일을 쓰지 않는다.
  .venv\\Scripts\\python.exe -X utf8 tools\\claude\\okjeol_draft_backtest.py [--from 2026-12-05] [--json]

무엇을 재나
- 판마다 최종 팀(우리 5 − 상대 밴 = 4, 상대 5 − 우리 밴 = 4)을 엔진 픽 점수 항목으로 점수 매기고, 그 점수가 승패를
  가르는지(AUC) 본다. 자기 전적 항목(own_record·own_vs)은 **그 판 날짜 앞 7일 옥절 판으로만** 계산(시간 분리).
- 결정 단위: draft-reasons의 픽 근거(후보별 항목 값, 그때 엔진이 쓴 값)로 '가중치를 바꾸면 1순위가 바뀌는 결정'을
  세고, 바뀌는 판과 안 바뀌는 판의 승률을 비교(바뀌는 판이 진 판에 몰려 있으면 변경이 유리).
- 선픽/후픽(픽 시간 간격 판별, okjeol_kpi K6와 같은 규칙)별로 나눠서 본다.

데이터: data-runtime/draft-reasons/*.jsonl(픽·밴·리더, match_id), data-runtime/world-arena.sqlite3(결과·날짜),
        data-reference(Lucksack 메타·리플레이 대응표). 승패 데이터는 옥절만(AGENTS.md 11-25 규칙).
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import json
import math
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
ACC = 'account2'
OWN_DAYS = 7
OWN_PRIOR = 30
OWN_VS_PRIOR, OWN_VS_CAP = 20, .02


# ---------------------------------------------------------------- data
def load_matches():
    db = sqlite3.connect(os.path.join(ROOT, 'data-runtime', 'world-arena.sqlite3'))
    res = {r[0]: (r[1], r[2]) for r in db.execute(
        "select id, day, result from rta_matches where account=?", (ACC,))}
    ev = collections.defaultdict(list)
    for f in sorted(glob.glob(os.path.join(ROOT, 'data-runtime', 'draft-reasons', '*.jsonl'))):
        with open(f, encoding='utf-8') as fh:
            for line in fh:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if j.get('account') == ACC and j.get('match_id') in res:
                    ev[j['match_id']].append(j)
    out = []
    for m, es in ev.items():
        day, result = res[m]
        if result not in ('victory', 'defeat'):
            continue
        es.sort(key=lambda e: e['at'])
        picks, seen = [], set()
        for p in (e for e in es if e['kind'] == 'pick'):
            if p.get('picked') and p['picked'] not in seen:
                seen.add(p['picked'])
                picks.append(p)
        bans = [e for e in es if e['kind'] == 'ban']
        ban = bans[-1] if bans else {}
        opp5 = [str(s['id']) for s in ban.get('slots') or [] if s.get('id')]
        own5 = [str(x) for x in ban.get('own') or []]
        if len(set(opp5)) != 5 or len(set(own5)) != 5:
            continue
        final = next((l['final_own'] for l in reversed([e for e in es if e['kind'] == 'leader'])
                      if len(l.get('final_own') or ()) == 4), None)
        ours = [str(x) for x in final] if final else own5
        left = [x for x in opp5 if x != str(ban.get('chosen_id'))]
        order = None
        if len(picks) >= 3:
            g1, g2 = picks[1]['at'] - picks[0]['at'], picks[2]['at'] - picks[1]['at']
            order = 'second' if (g1 < 2.5 and g1 < g2) else 'first'
        out.append(dict(match=m, day=day, win=result == 'victory', order=order, picks=picks,
                        own5=own5, ours=ours, opp5=opp5, left=left))
    out.sort(key=lambda d: (d['day'], d['picks'][0]['at'] if d['picks'] else 0))
    return out


def own_tables(matches, day):
    """옥절 자기 전적(그 날짜 앞 OWN_DAYS일): 몬스터·대전 쌍 → [판, 승] (tools/analyze_world_arena.own_stats와 같은 정의)."""
    lo = (dt.date.fromisoformat(day) - dt.timedelta(days=OWN_DAYS)).isoformat()
    mons, vs, n, w = {}, {}, 0, 0
    for d in matches:
        if not (lo <= d['day'] < day):
            continue
        n += 1
        w += d['win']
        for x in set(d['ours']):
            r = mons.setdefault(x, [0, 0]); r[0] += 1; r[1] += d['win']
            for e in set(d['left']):
                r = vs.setdefault((x, e), [0, 0]); r[0] += 1; r[1] += d['win']
    return mons, vs


def own_delta(mons, x):
    rows = mons.values()
    games = sum(g for g, _ in rows)
    mean = sum(v for _, v in rows) / games if games else .5
    rec = mons.get(x)
    return ((rec[1] - mean * rec[0]) / (rec[0] + OWN_PRIOR), mean) if rec else (0.0, mean)


def own_vs_delta(mons, vs, x, e):
    rec = vs.get((x, e))
    if not rec:
        return 0.0
    d, mean = own_delta(mons, x)
    v = (rec[1] - (mean + d) * rec[0]) / (rec[0] + OWN_VS_PRIOR)
    return max(-OWN_VS_CAP, min(OWN_VS_CAP, v))


# ---------------------------------------------------------------- team terms (engine units)
def team_terms(stats, policy, d, mons, vs):
    """우리 최종 4 × 상대 남은 4에 대한 엔진 픽 항목 합(rta_local.policy.individual_terms와 같은 단위·가중치 1)."""
    ours, left = d['ours'], d['left']
    t = {
        'data_base': sum(100 * policy.DATA_WEIGHT * (stats.base(x) + stats.popularity(x)) for x in ours),
        'vs': sum(100 * stats.vs(x, e) for x in ours for e in left),
        'syn': sum(100 * stats.synergy(x, y) for i, x in enumerate(ours) for y in ours[i + 1:]),
        'own_record': sum(100 * own_delta(mons, x)[0] for x in ours),
        'own_vs': sum(100 * own_vs_delta(mons, vs, x, e) for x in ours for e in left),
        'reply': sum(100 * v for x in ours for v in [_reply(policy, x, left)]),
        'meta_prior': sum(policy.meta_prior(x) for x in ours),
        'opp_base': -sum(100 * policy.DATA_WEIGHT * (stats.base(e) + stats.popularity(e)) for e in left),
    }
    return t


def _reply(policy, x, left):
    total = 0.0
    for n, wins in policy.reply_pairs(x, left).values():
        if n:
            total += max(-policy.REPLY_CAP, min(policy.REPLY_CAP, (wins - .5 * n) / (n + policy.REPLY_K)))
    return total


def auc(pairs):
    pos = [v for y, v in pairs if y]
    neg = [v for y, v in pairs if not y]
    if not pos or not neg:
        return None
    return sum((p > q) + .5 * (p == q) for p in pos for q in neg) / len(pos) / len(neg)


def boot_auc_diff(rows, fa, fb, n=400, seed=7):
    """Paired bootstrap of AUC(fb) − AUC(fa) over matches: (mean, 5%, 95%)."""
    import random
    rnd = random.Random(seed)
    diffs = []
    for _ in range(n):
        s = [rows[rnd.randrange(len(rows))] for _ in rows]
        a, b = auc([(r['win'], fa(r)) for r in s]), auc([(r['win'], fb(r)) for r in s])
        if a is not None and b is not None:
            diffs.append(b - a)
    diffs.sort()
    return sum(diffs) / len(diffs), diffs[int(.05 * len(diffs))], diffs[int(.95 * len(diffs)) - 1]


# ---------------------------------------------------------------- decision-level re-ranking
def decision_changes(matches, weights, since):
    """Logged pick decisions re-scored with term multipliers `weights` (others 1). Returns per-order
    (decisions, changed, win rate of matches with ≥1 change, win rate of matches without)."""
    out = {}
    for order in ('first', 'second', None):
        dec = ch = 0
        hit, miss = [], []
        for d in matches:
            if d['day'] < since or (order and d['order'] != order):
                continue
            changed = False
            for p in d['picks']:
                cands = [c for c in p.get('candidates') or [] if isinstance(c.get('individual'), (int, float))]
                if len(cands) < 2 or not p.get('opponents'):
                    continue
                dec += 1
                def score(c):
                    return c['individual'] + sum((m - 1) * (c.get(k) or 0.0) for k, m in weights.items())
                top_old = max(cands, key=lambda c: c['individual'])['id']
                top_new = max(cands, key=score)['id']
                if top_old != top_new:
                    ch += 1
                    changed = True
            (hit if changed else miss).append(d['win'])
        out[order or 'all'] = (dec, ch, hit, miss)
    return out


def ban_section(ms, since, half):
    from pathlib import Path
    from swmanager.skill_catalog import SkillPlanner
    from rta_local import meta_stats as MS
    from rta_local.policy import DraftPolicy
    import rta_local.weights as RW
    planner = SkillPlanner.load(Path(ROOT) / 'data-reference/swarfarm/catalog.json')
    meta = MS._load(MS.ACCOUNT_META[ACC])
    fb = MS.MetaStats(meta=MS._load(MS.FALLBACK_PATH), own={})
    pols = {}

    def pol(day):
        if day not in pols:
            mons, vs = own_tables(ms, day)
            lo = (dt.date.fromisoformat(day) - dt.timedelta(days=OWN_DAYS)).isoformat()
            en = {}
            for d in ms:
                if lo <= d['day'] < day:
                    for e in set(d['left']):
                        r = en.setdefault(e, [0, 0]); r[0] += 1; r[1] += d['win']
            own = {'accounts': {ACC: {'monsters': mons, 'leaders': {}, 'enemies': en,
                                      'vs': {f'{x}|{e}': v for (x, e), v in vs.items()}}}}
            pols[day] = DraftPolicy(planner, stats=MS.MetaStats(meta=meta, own=own, fallback=fb))
        return pols[day]

    orig = RW.w
    print("밴 재계산(엔진 ban_scores, 자기 전적 시간 분리) — 바뀌는 판 승률 vs 그대로, 앞 절반 → 뒤 절반")
    for k in (3.0, 0.0, 6.0, 9.0):
        RW.w = lambda key, default=None, _k=k: _k if key == 'draft.own_ban' else orig(key, default)
        cells = []
        try:
            for lo, hi in ((since, half), (half, '9999')):
                tot = rep = 0
                ch, same = [], []
                for d in ms:
                    if not (lo <= d['day'] < hi):
                        continue
                    opp = ['opponent:%d' % i for i in range(5)]
                    ident = dict(zip(opp, d['opp5']))
                    sc = pol(d['day']).ban_scores(opp, ident, d['own5'], ACC)
                    if not sc:
                        continue
                    best = ident[max(sc, key=sc.get)]
                    actual = next((x for x in d['opp5'] if x not in d['left']), None)
                    tot += 1
                    rep += best == actual
                    (same if best == actual else ch).append(d['win'])
                cells.append(f"실제와 같음 {rep}/{tot} · 바뀜 {wr(ch)} · 그대로 {wr(same)}")
        finally:
            RW.w = orig
        print(f"   own_ban {k:<4} " + "  →  ".join(cells))


def leader_section(ms, since):
    """좁은 속성 리더(최종 4 중 3마리 미만에 걸림)를 쓴 판의 승률 — 1.9.17 수정 뒤 0이 되어야 함."""
    try:
        cat = json.load(open(os.path.join(ROOT, 'data-reference', 'swarfarm', 'catalog.json'), encoding='utf8'))
    except (OSError, ValueError):
        return
    cat = cat.get('monsters', cat)
    lead = {}
    for f in glob.glob(os.path.join(ROOT, 'data-runtime', 'draft-reasons', '*.jsonl')):
        with open(f, encoding='utf-8') as fh:
            for line in fh:
                if '"leader"' not in line:
                    continue
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if j.get('account') == ACC and j.get('kind') == 'leader' and len(j.get('final_own') or ()) == 4:
                    lead[j['match_id']] = j
    narrow, other = [], []
    for d in ms:
        L = lead.get(d['match'])
        if d['day'] < since or not L:
            continue
        team = [str(x) for x in L['final_own']]
        ls = (cat.get(str(L.get('leader'))) or {}).get('leader_skill') or {}
        el = ls.get('area') == 'Element' or bool(ls.get('element'))
        cov = sum((cat.get(t) or {}).get('element') == ls.get('element') for t in team) if el else 4
        (narrow if el and cov < 3 else other).append(d['win'])
    print(f"리더: 좁은 속성 리더 사용 {wr(narrow)} · 그 밖 {wr(other)}  (1.9.17부터 다른 리더가 있으면 안 씀)")


def wr(xs):
    return f"{sum(xs)}/{len(xs)}={sum(xs) / len(xs):.0%}" if xs else '-'


# engine weights (policy.individual_terms, 옥절): data_base×1, vs×(DATA_WEIGHT+vs_extra), syn×(DATA_WEIGHT+syn_extra),
# own_record×own_weight, own_vs×own_weight, reply×reply_extra, meta_prior×1
def engine_weights(policy):
    return {'data_base': 1.0, 'vs': policy.DATA_WEIGHT + policy.vs_extra(),
            'syn': policy.DATA_WEIGHT + policy.syn_extra(), 'own_record': policy.own_weight(ACC),
            'own_vs': policy.own_weight(ACC), 'reply': policy.reply_extra(), 'meta_prior': 1.0, 'opp_base': 0.0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='since', default='2026-12-05', help='평가 시작 날짜(그 앞 7일은 자기 전적 계산용)')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()

    from rta_local.meta_stats import account_stats
    from rta_local.policy import DraftPolicy
    stats = account_stats(ACC)
    policy = DraftPolicy.__new__(DraftPolicy)   # 항목 계산에 필요한 메서드만 쓴다(몬스터 프로필 불필요)
    from rta_local.policy import draft_tiers
    policy.tiers = draft_tiers()

    ms = load_matches()
    test = [d for d in ms if d['day'] >= a.since]
    cache = {}
    for d in test:
        if d['day'] not in cache:
            cache[d['day']] = own_tables(ms, d['day'])
        d['t'] = team_terms(stats, policy, d, *cache[d['day']])

    W = engine_weights(policy)
    variants = {
        '현재 엔진 가중치': W,
        '자기 전적 끔(own 0)': {**W, 'own_record': 0, 'own_vs': 0},
        '자기 전적 1.5(12-06 전)': {**W, 'own_record': 1.5, 'own_vs': 1.5},
        'reply 끔': {**W, 'reply': 0},
        '자기 전적 1.5 + reply 끔': {**W, 'own_record': 1.5, 'own_vs': 1.5, 'reply': 0},
        'data_base ×2': {**W, 'data_base': 2.0},
        '자기 전적 1.5 + reply 끔 + data_base ×2': {**W, 'own_record': 1.5, 'own_vs': 1.5, 'reply': 0, 'data_base': 2.0},
    }

    def score(w):
        return lambda r: sum(w.get(k, 0) * v for k, v in r['t'].items())

    report = {'since': a.since, 'matches': len(test), 'terms': {}, 'variants': {}}
    print(f"옥절 드래프트 백테스트 — 평가 {a.since}~ {len(test)}판 (자기 전적은 각 판 날짜 앞 {OWN_DAYS}일로만)")
    print("항목별 AUC (팀 4 × 상대 4 합, 0.5=무관)   전체 | 선픽 | 후픽")
    for k in test[0]['t'] if test else ():
        vals = []
        for o in (None, 'first', 'second'):
            sub = [r for r in test if o is None or r['order'] == o]
            vals.append(auc([(r['win'], r['t'][k]) for r in sub]))
        report['terms'][k] = vals
        print(f"   {k:<11} " + " | ".join(f"{v:.3f}" if v is not None else '-' for v in vals))
    print("가중치 조합 AUC   전체 | 선픽 | 후픽   (현재 대비 차이, 판 단위 부트스트랩 90%)")
    base = score(W)
    for name, w in variants.items():
        f = score(w)
        vals = []
        for o in (None, 'first', 'second'):
            sub = [r for r in test if o is None or r['order'] == o]
            vals.append(auc([(r['win'], f(r)) for r in sub]))
        diff = boot_auc_diff(test, base, f) if w is not W else (0, 0, 0)
        report['variants'][name] = {'auc': vals, 'diff': diff}
        print(f"   {name:<34} " + " | ".join(f"{v:.3f}" for v in vals)
              + (f"   Δ {diff[0]:+.3f} ({diff[1]:+.3f}~{diff[2]:+.3f})" if w is not W else ''))
    print("반쪽 분할(앞 절반 / 뒤 절반 날짜) — 같은 방향인지")
    days = sorted({r['day'] for r in test})
    half = days[len(days) // 2] if days else None
    for name, w in variants.items():
        f = score(w)
        a1 = auc([(r['win'], f(r)) for r in test if r['day'] < half])
        a2 = auc([(r['win'], f(r)) for r in test if r['day'] >= half])
        print(f"   {name:<34} {a1:.3f} | {a2:.3f}")

    # 결정 단위: 기록된 후보 항목 값으로 다시 순위 → 1순위가 바뀌는 판이 진 판에 몰렸는가(앞/뒤 절반 따로)
    print("결정 재순위(픽 근거 기록, 항목 배수) — 바뀌는 판 승률 vs 안 바뀌는 판, 앞 절반 → 뒤 절반")
    dvars = {'own÷3': {'own_record': 1 / 3, 'own_vs': 1 / 3}, 'reply 0': {'reply': 0}, 'data_base ×2': {'data_base': 2},
             'own÷3+reply 0': {'own_record': 1 / 3, 'own_vs': 1 / 3, 'reply': 0}, 'vs_extra ×1.5': {'vs_extra': 1.5}}
    for name, w in dvars.items():
        cells = []
        for lo, hi in ((a.since, half), (half, '9999')):
            part = [d for d in ms if lo <= d['day'] < hi]
            dec, ch, hit, miss = decision_changes(part, w, lo)['all']
            cells.append(f"바뀜 {ch}/{dec} 판 {wr(hit)} · 그대로 {wr(miss)}")
        print(f"   {name:<14} " + "  →  ".join(cells))

    # 밴: 실제 엔진 ban_scores를 시간 분리 자기 전적으로 다시 계산(own_ban 가중치 변형)
    try:
        ban_section(ms, a.since, half)
    except Exception as exc:          # 보고용 — 실패해도 나머지 출력 유지
        print("밴 재계산 실패:", exc)
    leader_section(ms, a.since)
    if a.json:
        print(json.dumps(report, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main()
