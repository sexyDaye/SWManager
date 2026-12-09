"""Design 34 B — prediction benchmark on 심판자3 replays (user 2026-12-02: "게임이 시작되었을때 누가 승리할 확률이 높은지
예측하고, 각 몬스터들이 자기 턴에 누굴 때리고 어떤 스킬을 쓸지 예측해서 맞추도록 학습해서 정확도를 높여").

Split by replay time: oldest 70% = train, newest 30% = test (the replays are other players: an imitation yardstick).
B1 winner at battle start (fielded 4 v 4 + leaders, no draft): score = Σ vs + 1.5 Σ synergy (+ fitted extras)
B2 skill per active turn (named, not passive): label = slot. Models: always-1 / highest-ready (cooldown tracked from
   the actor's own observed turns, skill-kb cooldowns) / learned P(slot | monster, ready set) with backoff.
B3 target per single-target active turn: label = damaged enemy. Models: engine kill_order / lowest HP / keep focus /
   learned logistic ranker (features below) trained on train replays.
  .venv\\Scripts\\python.exe -X utf8 tools\\claude\\replay_bench.py [--save]   (--save writes data-reference/replay-policy.json)
"""
import collections
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
RT = ROOT / 'data-runtime'
KB = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']


def jl(p):
    return [json.loads(l) for l in Path(p).read_text(encoding='utf8').splitlines() if l.strip()]


def load():
    drafts = {r['key']: r for r in jl(RT / 'replay-drafts.jsonl') if r.get('left_result') in ('win', 'lose')}
    focus = {r['key']: r for r in jl(RT / 'replay-focus.jsonl') if r.get('layout_ok')}
    acts = collections.defaultdict(list)
    for a in jl(RT / 'replay-actions.jsonl'):
        acts[a['key']].append(a)
    return drafts, focus, acts


def split(keys, at):
    keys = sorted(keys, key=lambda k: at.get(k, ''))
    cut = int(len(keys) * .7)
    return set(keys[:cut]), set(keys[cut:])


def auc(y, s):
    y, s = np.asarray(y, float), np.asarray(s, float)
    pos, neg = s[y == 1], s[y == 0]
    if not len(pos) or not len(neg):
        return float('nan')
    return float(((pos[:, None] > neg[None, :]).sum() + .5 * (pos[:, None] == neg[None, :]).sum()) / len(pos) / len(neg))


# ---------------------------------------------------------------- B1 winner at start
def b1(drafts, train, test):
    import itertools
    from rta_local.meta_stats import account_stats
    S = account_stats('account2')

    def team(side):
        return [m['cid'] for m in side if not m.get('banned')]

    def lead(side):
        return next((m['cid'] for m in side if m.get('leader') and not m.get('banned')), None)

    def feats(a, b, la):
        vs = sum(S.vs(x, y) for x in a for y in b)
        syn = sum(S.synergy(x, y) for x, y in itertools.combinations(a, 2))
        base = sum(S.base(x) for x in a)
        lr = (S.lead_rate(la) or 0.0) if la else 0.0
        return np.array([vs, syn, base, lr])

    rows = []
    for k, r in drafts.items():
        a, b = team(r['left']), team(r['right'])
        if len(a) != 4 or len(b) != 4:
            continue
        f = feats(a, b, lead(r['left'])) - feats(b, a, lead(r['right']))
        rows.append((k, f, r['left_result'] == 'win'))
    tr = [(f, y) for k, f, y in rows if k in train]
    te = [(f, y) for k, f, y in rows if k in test]
    Xtr, ytr = np.array([f for f, _ in tr]), np.array([y for _, y in tr], float)
    Xte, yte = np.array([f for f, _ in te]), np.array([y for _, y in te], float)
    simple = lambda X: X[:, 0] + 1.5 * X[:, 1]
    # fitted logistic on train
    mu, sd = Xtr.mean(0), Xtr.std(0) + 1e-9
    Z = np.hstack([np.ones((len(Xtr), 1)), (Xtr - mu) / sd])
    w = np.zeros(Z.shape[1])
    for _ in range(25):
        p = 1 / (1 + np.exp(-Z @ w))
        H = (Z * (p * (1 - p))[:, None]).T @ Z + np.eye(len(w))
        w -= np.linalg.solve(H, Z.T @ (p - ytr) + np.r_[0, w[1:]])
    fitted = np.hstack([np.ones((len(Xte), 1)), (Xte - mu) / sd]) @ w
    out = {'test_games': len(te),
           'matchup+1.5syn': {'acc': float(np.mean((simple(Xte) > 0) == (yte == 1))), 'auc': auc(yte, simple(Xte))},
           'fitted(vs,syn,base,lead)': {'acc': float(np.mean((fitted > 0) == (yte == 1))), 'auc': auc(yte, fitted),
                                        'w': [round(x, 3) for x in w]}}
    return out


# ---------------------------------------------------------------- shared turn reconstruction
DEBUFF_WINDOW = 15.0     # s: a debuff seen this recently is treated as active (replays carry no durations)
BEATS = {'Fire': 'Wind', 'Wind': 'Water', 'Water': 'Fire'}


def elem_adv(a, b):
    ea, eb = (KB.get(str(a)) or {}).get('element'), (KB.get(str(b)) or {}).get('element')
    if BEATS.get(ea) == eb or ({ea, eb} == {'Light', 'Dark'}):
        return 1.0
    if BEATS.get(eb) == ea:
        return -1.0
    return 0.0


def cooldowns(cid):
    m = KB.get(str(cid)) or {}
    return {str(s['slot']): (s.get('cooldown') or 0) for s in m.get('skills', []) if not s.get('passive')}


def turns(focus, acts, keys):
    """Yield per active named action: dict(key, side, actor, slot, ready, target, alive{cid:hp}, prev, aoe)."""
    for key in keys:
        rec = focus.get(key)
        if not rec:
            continue
        slots = {}
        for k, v in rec['slots'].items():
            if v.get('cid') and v.get('hp'):
                slots[v['cid']] = (k.split(':')[0], v['hp'])
        own_turn = collections.Counter()
        last = collections.defaultdict(dict)
        prev = {}
        deb = collections.defaultdict(dict)        # cid -> {debuff: (time, applier)}
        hits = collections.Counter()               # cid -> damage taken so far
        for a in sorted(acts.get(key, ()), key=lambda a: a['t']):
            for c, effs in (a.get('new_debuffs') or {}).items():
                for e in effs:
                    deb[c][e] = (a['t'], str(a['actor']))
            if a.get('passive'):
                for c, d in (a.get('damage') or {}).items():
                    hits[c] += d
                if a['damage']:
                    prev[a['side']] = max(a['damage'], key=a['damage'].get)
                continue
            actor, slot = str(a['actor']), str(a['skill'])
            cds = cooldowns(actor)
            own_turn[actor] += 1
            n = own_turn[actor]
            ready = sorted(s for s, cd in cds.items()
                           if s == '1' or s not in last[actor] or n - last[actor][s] > cd)
            alive = {}
            for c, (side, hp) in slots.items():
                if side == a['side']:
                    continue
                v = 1.0
                for ts, h in hp:
                    if ts > a['t']:
                        break
                    v = h
                if v > .005:
                    alive[c] = v
            tgt = next(iter(a['damage'])) if len(a['damage']) == 1 and not a.get('aoe') else None
            act = lambda c, names, win=DEBUFF_WINDOW: any(n in deb[c] and a['t'] - deb[c][n][0] <= win for n in names)
            # the debuffs of this action itself are already in deb: only earlier ones count
            for c, effs in (a.get('new_debuffs') or {}).items():
                for e in effs:
                    if deb[c].get(e, (0,))[0] == a['t']:
                        deb[c].pop(e, None)
            provoker = deb[actor]['provoke'][1] if act(actor, ('provoke',)) else None
            ctx = {c: {'defbreak': act(c, ('defense_break',)), 'disabled': act(c, ('stun', 'sleep', 'freeze')),
                       'dmg_taken': hits[c], 'elem': elem_adv(actor, c)} for c in alive}
            yield {'key': key, 'side': a['side'], 'actor': actor, 'slot': slot, 'ready': ready, 'target': tgt,
                   'alive': alive, 'prev': prev.get(a['side']), 'aoe': a.get('aoe'), 'provoker': provoker,
                   'silenced': act(actor, ('silence', 'oblivion')), 'turn_no': n, 'ctx': ctx,
                   'any_low': any(h <= .3 for h in alive.values())}
            for c, effs in (a.get('new_debuffs') or {}).items():
                for e in effs:
                    deb[c][e] = (a['t'], actor)
            for c, d in (a.get('damage') or {}).items():
                hits[c] += d               # after the prediction: no leakage of this action's own damage
            last[actor][slot] = n
            if a['damage']:
                prev[a['side']] = max(a['damage'], key=a['damage'].get)


# ---------------------------------------------------------------- B2 skill
_V2 = None


def v2_records():
    """2026-12-02 design 34 §7.5: skill-bar records (data-runtime/ml/replays, turns_v 2) carry the exact ready skills."""
    global _V2
    if _V2 is None:
        _V2 = {}
        for p in (RT / 'ml' / 'replays').glob('*.json'):
            try:
                r = json.loads(p.read_text(encoding='utf8'))
            except ValueError:
                continue
            if r.get('turns_v') == 2:
                _V2[r['key']] = r
    return _V2


def v2_turns(keys):
    for key in keys:
        r = v2_records().get(key)
        if not r:
            continue
        n = collections.Counter()
        for t in r['turns']:
            if t['passive']:
                continue
            n[t['actor']] += 1
            if not t.get('slot') or not t.get('ready'):
                continue
            cds = cooldowns(t['actor'])
            ready = sorted(s for s in t['ready'] if s in cds) or ['1']
            low = any(v['hp'] <= .3 and v['hp'] > .005 for c, v in t['state'].items() if v['side'] != t['side'])
            yield {'key': key, 'actor': t['actor'], 'slot': t['slot'], 'ready': ready, 'any_low': low,
                   'turn_no': n[t['actor']], 'silenced': False}


def b2(focus, acts, train, test):
    v2 = set(v2_records())
    tr = list(turns(focus, acts, set(train) - v2)) + list(v2_turns(set(train) & v2))
    te = list(turns(focus, acts, set(test) - v2)) + list(v2_turns(set(test) & v2))
    counts = collections.defaultdict(collections.Counter)      # (actor, ready-set) -> slot
    by_actor = collections.defaultdict(collections.Counter)
    for t in tr:
        counts[(t['actor'], tuple(t['ready']))][t['slot']] += 1
        by_actor[t['actor']][t['slot']] += 1

    ctx_counts = collections.defaultdict(collections.Counter)
    for t in tr:
        ctx_counts[(t['actor'], tuple(t['ready']), t['any_low'], min(t['turn_no'], 3))][t['slot']] += 1

    def learned_ctx(t):
        if t.get('silenced') and '1' in t['ready']:
            pass
        c = ctx_counts.get((t['actor'], tuple(t['ready']), t['any_low'], min(t['turn_no'], 3)))
        if c and sum(c.values()) >= 3:
            return c.most_common(1)[0][0]
        return learned(t)

    def learned(t):
        c = counts.get((t['actor'], tuple(t['ready'])))
        if c and sum(c.values()) >= 3:
            return c.most_common(1)[0][0]
        c = by_actor.get(t['actor'])
        if c:
            ready = [s for s in c if s in t['ready']] or list(c)
            return max(ready, key=lambda s: c[s])
        return max(t['ready']) if t['ready'] else '1'

    models = {'항상 1스킬': lambda t: '1',
              '쿨 끝난 가장 높은 스킬(현재 엔진 기본)': lambda t: max(t['ready']) if t['ready'] else '1',
              '학습: 몬스터×준비 스킬별 빈도': learned,
              '학습+상황(딸피 적·턴 순번)': learned_ctx}
    res = {name: float(np.mean([f(t) == t['slot'] for t in te])) for name, f in models.items()}
    policy = {'by_state': {'%s|%s' % (a, ','.join(r)): dict(c) for (a, r), c in counts.items() if sum(c.values()) >= 3},
              'by_actor': {a: dict(c) for a, c in by_actor.items() if sum(c.values()) >= 5}}
    return {'train_turns': len(tr), 'test_turns': len(te), 'acc': res}, policy


# ---------------------------------------------------------------- B3 target
def tfeats(c, hp, alive, prev, t=None):
    from rta_local.threat import base_danger
    hps = sorted(alive.values())
    x = (t or {}).get('ctx', {}).get(c, {})
    return [hp, float(hp <= .30), float(c == prev), base_danger(c) / 50.0, float(hp == hps[0]),
            float(c == prev) * hp, len(alive) / 4.0,
            x.get('elem', 0.0), float(bool(x.get('defbreak'))), float(bool(x.get('disabled'))),
            min(x.get('dmg_taken', 0.0), 2.0), float(c == (t or {}).get('provoker'))]


TNAMES = ['hp', 'hp<=30%', '직전 대상', '기본 위협/50', '최저 체력', '직전×hp', '적 수/4',
          '속성 유리', '방깎', '행동불능', '누적 피해', '도발한 적']


def b3(focus, acts, train, test):
    tr = [t for t in turns(focus, acts, train) if t['target'] in t['alive'] and len(t['alive']) >= 2]
    te = [t for t in turns(focus, acts, test) if t['target'] in t['alive'] and len(t['alive']) >= 2]
    # conditional logit by SGD on softmax over candidates
    dim = len(TNAMES)
    w = np.zeros(dim)
    data = [(np.array([tfeats(c, h, t['alive'], t['prev'], t) for c, h in t['alive'].items()]),
             list(t['alive']).index(t['target'])) for t in tr]
    for epoch in range(120):
        g = np.zeros(dim)
        for X, i in data:
            s = X @ w
            p = np.exp(s - s.max())
            p /= p.sum()
            g += X[i] - p @ X
        w += .5 * g / len(data) - .01 * w
    from rta_local.policy import kill_order
    from types import SimpleNamespace as NS

    def engine(t):
        units = [NS(id=i, uid='r:%s:%d' % (c, i), com2us_id=c, hp=h, alive=True, selectable=True, buffs=(),
                    debuffs=(), status_turns=None, affinity=None) for i, (c, h) in enumerate(sorted(t['alive'].items()))]
        return kill_order(units)[0].com2us_id

    def learned(t):
        cs = list(t['alive'])
        X = np.array([tfeats(c, t['alive'][c], t['alive'], t['prev'], t) for c in cs])
        return cs[int(np.argmax(X @ w))]

    models = {'무작위 기대값': None,
              '현재 엔진 kill_order': engine,
              '가장 낮은 체력': lambda t: min(t['alive'], key=t['alive'].get),
              '직전 대상 유지 → 낮은 체력': lambda t: t['prev'] if t['prev'] in t['alive'] else min(t['alive'], key=t['alive'].get),
              '학습 랭커(train 리플레이)': learned}
    res = {}
    for name, f in models.items():
        if f is None:
            res[name] = float(np.mean([1 / len(t['alive']) for t in te]))
        else:
            res[name] = float(np.mean([f(t) == t['target'] for t in te]))
    names = TNAMES
    return {'train_turns': len(tr), 'test_turns': len(te), 'acc': res,
            'weights': dict(zip(names, [round(x, 3) for x in w]))}, w.tolist()


def main():
    drafts, focus, acts = load()
    at = {k: r.get('at', '') for k, r in drafts.items()}
    at.update({k: r.get('at', '') for k, r in focus.items() if k not in at})
    dtr, dte = split(set(drafts), at)              # drafts and battle records are separate captures
    ftr, fte = split(set(focus) & set(acts), at)
    out = {'built': time.strftime('%Y-%m-%d %H:%M'), 'draft_replays': [len(dtr), len(dte)],
           'battle_replays': [len(ftr), len(fte)]}
    out['B1'] = b1(drafts, dtr, dte)
    out['B2'], skill_policy = b2(focus, acts, ftr, fte)
    out['B3'], tw = b3(focus, acts, ftr, fte)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if '--save' in sys.argv:
        # the deployed policy learns from every battle replay; the benchmark numbers above stay train/test
        _, skill_policy = b2(focus, acts, ftr | fte, fte)
        _, tw = b3(focus, acts, ftr | fte, fte)
        (ROOT / 'data-reference/replay-policy.json').write_text(json.dumps(
            {'built': out['built'], 'source': 'tools/claude/replay_bench.py (심판자3 리플레이 train split)',
             'skill': skill_policy, 'target_weights': tw, 'bench': out}, ensure_ascii=False, indent=0), encoding='utf8')


if __name__ == '__main__':
    main()
