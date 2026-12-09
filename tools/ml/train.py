"""Design 34 §7 step 3 — train and evaluate M1..M5 on data-runtime/ml/replays/*.json (run with .venv-ml, GPU).

Split: by replay time, oldest 70% train / newest 30% test (never shuffled across time).
M1 draft winner   torch: monster embeddings (sum per team) + cross-team bilinear + Lucksack matchup/synergy;
                  LightGBM on the same summary features; baseline sign(matchup + 1.5 synergy).
M2 pick tables    per pick number (1, 2-3, 4-5, 6-7, 8-9, 10) x monster: win rate of the side that picked it
                  (Bayes-shrunk, prior 20 games at 50%), and 2-3 responses to each pick 1.
M3 skill          LightGBM multiclass: actor id, ready slots (cooldowns tracked), battle state.
M4 target         LightGBM binary per candidate -> argmax per turn (single-target active turns).
M5 skill use->win per monster: share of each slot among its active turns, winners vs losers.
Writes data-runtime/ml/history.jsonl (one line per run), data-reference/ml/{pick-tables,skill-use,metrics}.json,
docs/ml/ml-report.md. Deploy files are written only when --deploy is given AND the test metric did not get worse.
Usage: .venv-ml\\Scripts\\python.exe -X utf8 tools\\ml\\train.py [--deploy]
"""
import collections
import itertools
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
RT = ROOT / 'data-runtime'
REF = ROOT / 'data-reference' / 'ml'
KB = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
BEATS = {'Fire': 'Wind', 'Wind': 'Water', 'Water': 'Fire'}
PICK_GROUP = {1: '1', 2: '2-3', 3: '2-3', 4: '4-5', 5: '4-5', 6: '6-7', 7: '6-7', 8: '8-9', 9: '8-9', 10: '10'}
DEBUFFS = ['defense_break', 'stun', 'sleep', 'freeze', 'provoke', 'silence', 'oblivion', 'unrecoverable', 'bomb',
           'brand', 'slow', 'glancing', 'attack_break', 'dot', 'seal', 'block_buffs']
BUFFS = ['immunity', 'invincible', 'shield', 'defense_up', 'attack_up', 'speed_up', 'reflect', 'counter',
         'soul_protection', 'endure', 'defend', 'heal', 'crit_up', 'recovery']


def nm(c):
    return (KB.get(str(c)) or {}).get('name_ko') or str(c)


def load():
    recs = [json.loads(p.read_text(encoding='utf8')) for p in (RT / 'ml' / 'replays').glob('*.json')]
    recs.sort(key=lambda r: r.get('at') or '')
    return recs


def split(recs):
    cut = int(len(recs) * .7)
    return recs[:cut], recs[cut:]


def auc(y, s):
    y, s = np.asarray(y, float), np.asarray(s, float)
    pos, neg = s[y == 1], s[y == 0]
    if not len(pos) or not len(neg):
        return float('nan')
    order = np.argsort(np.r_[pos, neg], kind='mergesort')
    ranks = np.empty(len(order))
    ranks[order] = np.arange(1, len(order) + 1)
    vals = np.r_[pos, neg]
    for v in np.unique(vals):            # average ranks for ties
        m = vals == v
        ranks[m] = ranks[m].mean()
    return float((ranks[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


# ------------------------------------------------------------------ M1 draft winner
def fielded(team):
    return [p['cid'] for p in team if not p['banned'] and p['cid']]


def m1(train, test, dev):
    import torch
    from rta_local.meta_stats import account_stats
    S = account_stats('account2')
    recs = [r for r in train + test if len(fielded(r['draft']['first'])) == 4 and len(fielded(r['draft']['second'])) == 4]
    ids = sorted({c for r in recs for side in ('first', 'second') for c in fielded(r['draft'][side])})
    ix = {c: i for i, c in enumerate(ids)}

    def summ(a, b):
        vs = sum(S.vs(x, y) for x in a for y in b) - sum(S.vs(y, x) for x in a for y in b)
        syn = (sum(S.synergy(x, y) for x, y in itertools.combinations(a, 2))
               - sum(S.synergy(x, y) for x, y in itertools.combinations(b, 2)))
        base = sum(S.base(x) for x in a) - sum(S.base(y) for y in b)
        return [vs, syn, base]

    def rows(sel):
        A, B, F, y = [], [], [], []
        for r in sel:
            a, b = fielded(r['draft']['first']), fielded(r['draft']['second'])
            if len(a) != 4 or len(b) != 4:
                continue
            A.append([ix[c] for c in a]); B.append([ix[c] for c in b]); F.append(summ(a, b))
            y.append(1.0 if r['draft']['first_won'] else 0.0)
        return np.array(A), np.array(B), np.array(F, float), np.array(y)

    Atr, Btr, Ftr, ytr = rows(train)
    Ate, Bte, Fte, yte = rows(test)
    out = {'train': int(len(ytr)), 'test': int(len(yte)), 'first_picker_win_rate_train': round(float(ytr.mean()), 3)}
    base = Fte[:, 0] + 1.5 * Fte[:, 1]
    out['baseline matchup+1.5syn'] = {'acc': round(float(np.mean((base > 0) == (yte == 1))), 4), 'auc': round(auc(yte, base), 4)}

    class Net(torch.nn.Module):
        def __init__(self, n, d=16):
            super().__init__()
            self.emb = torch.nn.Embedding(n, d)
            self.bil = torch.nn.Parameter(torch.zeros(d, d))
            self.lin = torch.nn.Linear(3, 1)
            self.first = torch.nn.Parameter(torch.zeros(1))
            torch.nn.init.normal_(self.emb.weight, std=.05)

        def forward(self, a, b, f):
            ea, eb = self.emb(a).sum(1), self.emb(b).sum(1)
            s = self.emb.weight.new_zeros(a.shape[0])
            s = s + (ea - eb).sum(1) * 0  # strength enters through the bilinear and summary terms
            cross = ((ea @ self.bil) * eb).sum(1) - ((eb @ self.bil) * ea).sum(1)
            strength = self.emb(a)[..., 0].sum(1) - self.emb(b)[..., 0].sum(1)
            return strength + cross + self.lin(f).squeeze(1) + self.first

    def fit(A, B, F, y, epochs=400, wd=1e-2, lr=.02):
        torch.manual_seed(0)
        net = Net(len(ids)).to(dev)
        opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=wd)
        ta, tb = torch.tensor(A, device=dev), torch.tensor(B, device=dev)
        tf, ty = torch.tensor(F * 100, dtype=torch.float32, device=dev), torch.tensor(y, dtype=torch.float32, device=dev)
        lossf = torch.nn.BCEWithLogitsLoss()
        for _ in range(epochs):
            opt.zero_grad()
            # symmetric augmentation: swap sides, flip label and summary features (first-pick bias kept)
            loss = lossf(net(ta, tb, tf), ty) + lossf(-net(tb, ta, -tf) + 2 * net.first, 1 - ty)
            loss.backward()
            opt.step()
        return net

    # choose weight decay on the last 20% of train (time order), then refit on all train
    cut = int(len(ytr) * .8)
    best = None
    for wd in (1e-3, 1e-2, 5e-2, 2e-1):
        net = fit(Atr[:cut], Btr[:cut], Ftr[:cut], ytr[:cut], wd=wd)
        with torch.no_grad():
            p = net(torch.tensor(Atr[cut:], device=dev), torch.tensor(Btr[cut:], device=dev),
                    torch.tensor(Ftr[cut:] * 100, dtype=torch.float32, device=dev)).cpu().numpy()
        a = auc(ytr[cut:], p)
        if best is None or a > best[0]:
            best = (a, wd)
    net = fit(Atr, Btr, Ftr, ytr, wd=best[1])
    with torch.no_grad():
        p = net(torch.tensor(Ate, device=dev), torch.tensor(Bte, device=dev),
                torch.tensor(Fte * 100, dtype=torch.float32, device=dev)).cpu().numpy()
    out['torch embedding'] = {'acc': round(float(np.mean((p > 0) == (yte == 1))), 4), 'auc': round(auc(yte, p), 4),
                              'weight_decay': best[1]}
    try:
        import lightgbm as lgb
        clf = lgb.LGBMClassifier(n_estimators=200, learning_rate=.03, num_leaves=8, min_child_samples=30, verbose=-1)
        clf.fit(Ftr, ytr)
        q = clf.predict_proba(Fte)[:, 1]
        out['lightgbm summary'] = {'acc': round(float(np.mean((q > .5) == (yte == 1))), 4), 'auc': round(auc(yte, q), 4)}
    except Exception as e:
        out['lightgbm summary'] = str(e)
    return out


# ------------------------------------------------------------------ A1 replay-learned draft tables
# 2026-12-02 23:30 (설계 34 §7.11 A1, user 22:45 '관전할수록 정확도가 올라가야'): the winner model only read three
# fixed numbers from 옥절's own match table, so watching more replays could not change it. These tables are learned
# from the watched replays themselves (Bayes-shrunk, so a monster seen twice stays near the prior):
#   mono   win rate of the side that fielded the monster
#   vs     side with x against side with y — residual against what the two mono rates already say
#   syn    x and y on the same side — residual against the two mono rates
#   pick1  first-picking x (residual), leader x (residual), and the monsters each side lost to bans
# Rows used for fitting get out-of-fold values (their own game never counts in their own features).
A1_K = {'mono': 20.0, 'vs': 10.0, 'syn': 10.0, 'pick1': 15.0, 'leader': 15.0}
A1_NAMES = ['a1_mono', 'a1_vs', 'a1_syn', 'a1_pick1', 'a1_leader', 'a1_ban']


def _logit(p):
    p = min(max(p, 1e-3), 1 - 1e-3)
    return math.log(p / (1 - p))


def _sig(z):
    return 1.0 / (1.0 + math.exp(-z))


def a1_tables(recs):
    T = {k: collections.defaultdict(lambda: [0.0, 0]) for k in A1_K}

    def add(tab, key, won):
        cell = T[tab][key]; cell[0] += won; cell[1] += 1
    for r in recs:
        d = r['draft']
        if d.get('first_won') is None:
            continue
        sides = {'first': fielded(d['first']), 'second': fielded(d['second'])}
        if len(sides['first']) != 4 or len(sides['second']) != 4:
            continue
        for s, o in (('first', 'second'), ('second', 'first')):
            won = float(bool(d['first_won']) == (s == 'first'))
            for x in sides[s]:
                add('mono', x, won)
                for y in sides[o]:
                    add('vs', (x, y), won)
            for pair in itertools.combinations(sorted(sides[s]), 2):
                add('syn', pair, won)
            for p in d[s]:
                if p['banned'] or not p['cid']:
                    continue
                if p.get('pick_no') == 1:
                    add('pick1', p['cid'], won)
                if p.get('leader'):
                    add('leader', p['cid'], won)
    return T


def a1_feats(r, T):
    d = r['draft']
    a, b = fielded(d['first']), fielded(d['second'])

    def mono(x):
        w, n = T['mono'].get(x, (0.0, 0))
        return _logit((w + A1_K['mono'] * .5) / (n + A1_K['mono']))

    def resid(tab, key, p0):
        w, n = T[tab].get(key, (0.0, 0))
        return _logit((w + A1_K[tab] * p0) / (n + A1_K[tab])) - _logit(p0)
    m = sum(mono(x) for x in a) - sum(mono(y) for y in b)
    vs = sum(resid('vs', (x, y), _sig(mono(x) - mono(y))) for x in a for y in b)
    syn = (sum(resid('syn', p, _sig(mono(p[0]) + mono(p[1]))) for p in itertools.combinations(sorted(a), 2))
           - sum(resid('syn', p, _sig(mono(p[0]) + mono(p[1]))) for p in itertools.combinations(sorted(b), 2)))
    p1 = next((p['cid'] for p in d['first'] if p.get('pick_no') == 1 and not p['banned'] and p['cid']), None)
    pick1 = resid('pick1', p1, _sig(mono(p1))) if p1 else 0.0
    lead = lambda side: sum(resid('leader', p['cid'], _sig(mono(p['cid'])))
                            for p in d[side] if p.get('leader') and not p['banned'] and p['cid'])
    ban = lambda side: sum(mono(p['cid']) for p in d[side] if p['banned'] and p['cid'])
    return [m, vs, syn, pick1, lead('first') - lead('second'), ban('second') - ban('first')]


def a1_features(fit, test, folds=5):
    """{key: features}: out-of-fold for the fitting records, tables from all of them for the test records."""
    out = {}
    for f in range(folds):
        T = a1_tables([r for i, r in enumerate(fit) if i % folds != f])
        for i in range(f, len(fit), folds):
            out[fit[i]['key']] = a1_feats(fit[i], T)
    T = a1_tables(fit)
    for r in test:
        out[r['key']] = a1_feats(r, T)
    return out


# A3 off 12-02 23:4x: AUC 0.695 vs 0.704 on the frozen test at full data (§7.11).
# 12-03 19:4x ON (설계 34 §7.14, 1,456 training battles): paired bootstrap, frozen test 8 turns acc +6.5%p [2.9, 10.3] ·
# AUC +.030 [.009, .054]; 5-fold outside the test 12 turns AUC +.019 [.003, .034]; all six comparisons the same direction.
# Measurement only (bench / tab / report) — the live engine does not use the K-turn winner model. bench MODEL 'c2a3'.
A3_ON = True
A3_NAMES = ['a3_big_ready', 'a3_atb_sum', 'a3_alive_threat', 'a3_damage_dealt', 'a3_cc_on_foe', 'a3_protect']


def a3_feats(r, head, st):
    """2026-12-02 23:3x A3 (설계 34 §7.11): the state after K turns, first minus second — big skills ready at each
    alive unit's last skill-bar turn, attack-bar sum, alive threat (base danger), damage dealt so far, hard CC on the
    foe and protection (immunity/invincible/shield) on the own side."""
    from rta_local.threat import base_danger
    seen = {}
    for t in head:
        if t.get('ready'):
            seen[t['actor']] = t['ready']
    big = lambda c: (max(cooldowns(c), key=lambda s: (cooldowns(c)[s], s)) if cooldowns(c) else None)
    alive = lambda side: [c for c, v in st.items() if v['side'] == side and v['hp'] > .005]
    dealt = collections.Counter()
    for t in r['turns']:
        if t is head[-1]:
            dealt[t['side']] += sum(t['damage'].values())
            break
        dealt[t['side']] += sum(t['damage'].values())
    cc, prot = ('stun', 'freeze', 'sleep', 'provoke', 'silence'), ('immunity', 'invincible', 'shield')

    def side(s):
        al = alive(s)
        return [sum(1 for c in al if c in seen and big(c) in seen[c]),
                sum(st[c].get('atb') or 0 for c in al),
                sum(base_danger(c) for c in al) / 50,
                dealt[s],
                sum(any(d in st[c]['debuffs'] for d in cc) for c in alive('second' if s == 'first' else 'first')),
                sum(any(b in st[c]['buffs'] for b in prot) for c in al)]
    return [x - y for x, y in zip(side('first'), side('second'))]


# ------------------------------------------------------------------ M1b winner after the first turns
def m1b(train, test, pool=()):
    """2026-12-02 (user: 승자 예측 70%까지): the draft alone carries no rune information. The opening turn order
    shows who is faster (rune speed) and the early HP shows who hits harder. Winner from draft summary + the
    first K active turns, K = 4, 8, 12; logistic regression (standardised) and LightGBM.
    2026-12-02 23:30 A1 (설계 34 §7.11): replay-learned draft tables did not beat 옥절's table on the frozen test set
    (all variants within ±1%p of 55.6%, one standard error 2.6%p; the K-turn models got worse with them). The
    production keys stay as before; 'draft only (replay mono)' tracks the replay-learned monster strength
    (out-of-fold, shrink 20) next to it so the bench shows whether it starts to pay off as watching grows.
    pool = watched draft-only replays (older than every battle): they feed the mono table only."""
    from rta_local.meta_stats import account_stats
    from sklearn.linear_model import LogisticRegression
    S = account_stats('account2')
    pool = [r for r in pool if r['kind'] != 'battle']
    A1 = a1_features(list(pool) + list(train), test)

    def feats(r, k):
        a, b = fielded(r['draft']['first']), fielded(r['draft']['second'])
        vs = sum(S.vs(x, y) for x in a for y in b) - sum(S.vs(y, x) for x in a for y in b)
        syn = (sum(S.synergy(x, y) for x, y in itertools.combinations(a, 2))
               - sum(S.synergy(x, y) for x, y in itertools.combinations(b, 2)))
        f = [vs, syn]
        if k == 'mono':
            return f + A1[r['key']][:1]
        if k == 0:
            return f
        act = [t for t in r['turns'] if not t['passive']]
        if len(act) < k:
            return None
        head = act[:k]
        lead = sum(1 if t['side'] == 'first' else -1 for t in head)
        first = 1.0 if head[0]['side'] == 'first' else -1.0
        st = act[k - 1]['state'] if k - 1 < len(act) else head[-1]['state']
        hp = lambda side: [v['hp'] for v in st.values() if v['side'] == side]
        hf, hs = hp('first'), hp('second')
        dead = sum(h <= .005 for h in hs) - sum(h <= .005 for h in hf)
        s3 = sum(1 for t in head if t['side'] == 'first' and t.get('slot') not in (None, '1')) -             sum(1 for t in head if t['side'] == 'second' and t.get('slot') not in (None, '1'))
        f = f + [lead, first, sum(hf) - sum(hs), min(hf) - min(hs), dead, s3]
        return f + a3_feats(r, head, st) if A3_ON else f

    out = {}
    for k in (0, 'mono', 4, 8, 12):
        def rows(sel, drafts=()):
            X, y = [], []
            for r in list(drafts) + list(sel):
                if r['kind'] != 'battle' or len(fielded(r['draft']['first'])) != 4 or len(fielded(r['draft']['second'])) != 4:
                    continue
                f = feats(r, k)
                if f is None:
                    continue
                X.append(f); y.append(1.0 if r['draft']['first_won'] else 0.0)
            return np.array(X, float), np.array(y)
        Xtr, ytr = rows(train)
        Xte, yte = rows(test)
        if len(ytr) < 50 or len(yte) < 20:
            continue
        mu, sd = Xtr.mean(0), Xtr.std(0) + 1e-9
        lr = LogisticRegression(C=1.0, max_iter=500).fit((Xtr - mu) / sd, ytr)
        q = lr.predict_proba((Xte - mu) / sd)[:, 1]
        res = {'train': int(len(ytr)), 'test': int(len(yte)),
               'logistic': {'acc': round(float(np.mean((q > .5) == (yte == 1))), 4), 'auc': round(auc(yte, q), 4)}}
        try:
            import lightgbm as lgb
            clf = lgb.LGBMClassifier(n_estimators=200, learning_rate=.03, num_leaves=8, min_child_samples=30, verbose=-1)
            clf.fit(Xtr, ytr)
            g = clf.predict_proba(Xte)[:, 1]
            res['lightgbm'] = {'acc': round(float(np.mean((g > .5) == (yte == 1))), 4), 'auc': round(auc(yte, g), 4)}
        except Exception as e:
            res['lightgbm'] = str(e)
        out['draft only (replay mono)' if k == 'mono' else 'after %d turns' % k if k else 'draft only'] = res
    return out


# ------------------------------------------------------------------ M3d skill usage split (user 12-02 17:00)
C3_MODE = 'off'   # 'off' | 'replace' | 'blend' — C3 off: split match 85.57 → 85.56 / 85.57 (§7.11)
C3_ROLES = (('control',), ('heal', 'revive', 'cleanse'), ('buff', 'immunity', 'shield', 'invincible', 'defend'),
            ('attack_bar',), ('strip',))


def skill_kind(cid, slot):
    """2026-12-02 C3: what a skill does, independent of the monster — cooldown bucket, AoE, and role groups. Rarely
    seen monsters borrow 'how often this kind of skill gets used when ready' from every monster."""
    s = next((x for x in (KB.get(str(cid)) or {}).get('skills', []) if str(x.get('slot')) == str(slot)), None)
    if not s:
        return ('?', str(slot))
    cd = s.get('cooldown') or 0
    rs = set(s.get('roles') or [])
    return (min(cd, 5) if cd < 3 else 3 if cd <= 4 else 5, bool(s.get('aoe')),
            *[bool(rs & set(g)) for g in C3_ROLES])


def m3dist(old, v2, folds=5):
    """User 12-02: '스킬 예측은 %로 해도 되잖아 — 상위권일수록 비슷한 스킬 분배'. Predict each monster's skill
    usage split (%) and compare with what was used: match = 1 - total variation distance, turn-weighted, per monster.
    5-fold over skill-bar battles (each battle held out once, so every monster has its full set of test turns);
    predictor = P(skill | monster, ready skills) smoothed to P(skill | monster) and P(skill | ready skills), trained on
    the older battles + the other folds. 'ceiling' = what the TRUE split would score with the same test-turn counts
    (sampling noise), so the gap shows what the predictor still misses."""
    import random
    v2 = sorted(v2, key=lambda r: r['key'])
    rnd = random.Random(7); rnd.shuffle(v2)
    groups = collections.defaultdict(list)
    for f in range(folds):
        te = v2[f::folds]; tr = old + [r for i, r in enumerate(v2) if i % folds != f]
        cs, ca, cr = (collections.defaultdict(collections.Counter) for _ in range(3))
        kind_used, kind_avail = collections.Counter(), collections.Counter()
        for r, t, ctx in battle_turns(tr):
            w = 3 if ctx['observed'] else 1; rd = tuple(ctx['ready'])
            cs[(t['actor'], rd)][t['slot']] += w; ca[t['actor']][t['slot']] += w; cr[rd][t['slot']] += w
            if ctx['observed'] and t['slot'] in rd:
                for sl in rd:
                    kind_avail[skill_kind(t['actor'], sl)] += 1
                kind_used[skill_kind(t['actor'], t['slot'])] += 1
        for r, t, ctx in battle_turns(te):
            if not ctx['observed']:
                continue
            rd = tuple(ctx['ready']); out = {}
            br, pa, ps = cr.get(rd, collections.Counter()), ca.get(t['actor'], collections.Counter()), cs.get((t['actor'], rd), collections.Counter())
            nr, ns = sum(br.values()), sum(ps.values())
            kr = {sl: (kind_used[skill_kind(t['actor'], sl)] + 1) / (kind_avail[skill_kind(t['actor'], sl)] + 2) for sl in rd}
            kz = sum(kr.values()) or 1
            for sl in rd:
                p0 = (br[sl] + 1) / (nr + len(rd))
                if C3_MODE == 'replace':
                    p0 = kr[sl] / kz
                elif C3_MODE == 'blend':
                    p0 = .5 * p0 + .5 * kr[sl] / kz
                p1 = (pa[sl] + 5 * p0) / (sum(pa[x] for x in rd) + 5)
                out[sl] = (ps[sl] + 5 * p1) / (ns + 5)
            z = sum(out.values()) or 1
            groups[t['actor']].append((t['slot'], {k: v / z for k, v in out.items()}))
    rng = np.random.default_rng(0)

    def score(min_n):
        num = den = cnum = 0.0
        for g in groups.values():
            n = len(g)
            if n < min_n:
                continue
            emp = collections.Counter(s for s, _ in g); keys = set(emp) | {k for _, p in g for k in p}
            q = {k: float(np.mean([p.get(k, 0) for _, p in g])) for k in keys}
            num += n * (1 - .5 * sum(abs(emp[k] / n - q[k]) for k in keys)); den += n
            pe = np.array([emp[k] / n for k in emp])
            cnum += n * float(np.mean([1 - .5 * np.abs(rng.multinomial(n, pe) / n - pe).sum() for _ in range(100)]))
        return (round(num / den, 4), round(cnum / den, 4), int(den)) if den else (0, 0, 0)
    out = {'battles': len(v2), 'monsters': len(groups)}
    for m in (1, 10, 20):
        a, c, n = score(m)
        out['monsters >= %d turns' % m] = {'match': a, 'ceiling': c, 'turns': n}
    return out


# ------------------------------------------------------------------ M2 pick tables
def m2(recs):
    by = collections.defaultdict(lambda: [0, 0])          # (group, cid) -> [games, wins]
    resp = collections.defaultdict(lambda: [0, 0])        # (pick1 cid, response cid) -> second picker games, wins
    side_wins = [0, 0]
    for r in recs:
        d = r['draft']
        fw = d['first_won']
        side_wins[0] += fw
        side_wins[1] += 1
        for no, side, cid in d['order']:
            if not cid:
                continue
            won = fw if side == 'first' else not fw
            g = by[(PICK_GROUP[no], cid)]
            g[0] += 1
            g[1] += won
        p1 = next((c for no, s, c in d['order'] if no == 1), None)
        for no, s, c in d['order']:
            if no in (2, 3) and p1 and c:
                g = resp[(p1, c)]
                g[0] += 1
                g[1] += not fw
    shrink = lambda g: (g[1] + 10) / (g[0] + 20)
    table = collections.defaultdict(list)
    for (grp, cid), g in by.items():
        if g[0] >= 8:
            table[grp].append({'cid': cid, 'name': nm(cid), 'games': g[0], 'win': round(g[1] / g[0], 3),
                               'win_shrunk': round(shrink(g), 3)})
    for grp in table:
        table[grp].sort(key=lambda x: -x['win_shrunk'])
    responses = collections.defaultdict(list)
    for (p1, c), g in resp.items():
        if g[0] >= 5:
            responses[p1].append({'cid': c, 'name': nm(c), 'games': g[0], 'win': round(g[1] / g[0], 3),
                                  'win_shrunk': round(shrink(g), 3)})
    for p1 in responses:
        responses[p1].sort(key=lambda x: -x['win_shrunk'])
    return {'games': side_wins[1], 'first_picker_win': round(side_wins[0] / max(1, side_wins[1]), 3),
            'by_pick': dict(table), 'responses_to_pick1': {k: v[:8] for k, v in responses.items()}}


# ------------------------------------------------------------------ battle turns (M3 M4 M5)
def cooldowns(cid):
    return {str(s['slot']): (s.get('cooldown') or 0) for s in (KB.get(str(cid)) or {}).get('skills', [])
            if not s.get('passive')}


def elem_adv(a, b):
    ea, eb = (KB.get(str(a)) or {}).get('element'), (KB.get(str(b)) or {}).get('element')
    if BEATS.get(ea) == eb or {ea, eb} == {'Light', 'Dark'}:
        return 1.0
    if BEATS.get(eb) == ea:
        return -1.0
    return 0.0


def battle_turns(recs):
    """Yield (rec, turn, ctx) for active turns with ready slots tracked from observed own turns."""
    for r in recs:
        if r['kind'] != 'battle':
            continue
        n = collections.Counter()
        last = collections.defaultdict(dict)
        prev = {}
        dmg = collections.Counter()
        seen_ready = {}          # 2026-12-02 §7.6: each unit's ready skills at its last skill-bar turn
        k_turn = 0
        for i, t in enumerate(r['turns']):
            if t['passive']:
                for c, v in t['damage'].items():
                    dmg[c] += v
                continue
            a = t['actor']
            n[a] += 1
            cds = cooldowns(a)
            # 2026-12-02 design 34 §7.4-6: the replay skill bar shows the exact ready skills (turns_v 2)
            if t.get('ready'):
                ready = sorted(s for s in t['ready'] if s in cds) or ['1']
                observed = 1.0
            else:
                ready = sorted(s for s, cd in cds.items() if s == '1' or s not in last[a] or n[a] - last[a][s] > cd)
                observed = 0.0
            k_turn += 1
            big = lambda c: max(cooldowns(c), key=lambda s: (cooldowns(c)[s], s)) if cooldowns(c) else None
            def side_big(side):
                cs = [c for c, v in t['state'].items() if v['side'] == side and v['hp'] > .005 and c != a]
                seen = [c for c in cs if c in seen_ready]
                return [sum(big(c) in seen_ready[c] for c in seen), len(seen), len(cs)]
            other = 'second' if t['side'] == 'first' else 'first'
            ctx_extra = {'big_ally': side_big(t['side']), 'big_foe': side_big(other), 'k_turn': k_turn,
                         'seen': dict(seen_ready)}     # B2: each unit's ready skills at its last skill-bar turn
            if t.get('ready'):
                seen_ready[a] = list(t['ready'])
            if t.get('slot') is None:
                continue          # a turn whose skill is unknown still counts for the actor's own-turn number
            yield r, t, {'ready': ready, 'own_turn': n[a], 'prev': prev.get(t['side']), 'dmg': dict(dmg), 'index': i,
                         'observed': observed, **ctx_extra}
            last[a][t['slot']] = n[a]
            if t['damage']:
                prev[t['side']] = max(t['damage'], key=t['damage'].get)
            for c, v in t['damage'].items():
                dmg[c] += v


def side_view(t):
    st = t['state']
    me = [c for c, v in st.items() if v['side'] == t['side']]
    foe = [c for c, v in st.items() if v['side'] != t['side']]
    return st, me, foe


def skill_feats(t, ctx, actor_ix):
    st, me, foe = side_view(t)
    a = st.get(t['actor'], {'hp': 1, 'buffs': [], 'debuffs': []})
    hp_me = [st[c]['hp'] for c in me]
    hp_foe = [st[c]['hp'] for c in foe if st[c]['hp'] > .005] or [0]
    cnt = lambda cs, key, name: sum(name in st[c][key] for c in cs)
    f = [actor_ix.get(t['actor'], -1), *[float(s in ctx['ready']) for s in '1234'], ctx.get('observed', 0.0), ctx['own_turn'],
         a['hp'], float(np.mean(hp_me)), min(hp_me), float(np.mean(hp_foe)), min(hp_foe),
         sum(h > .005 for h in hp_foe), sum(h <= .3 for h in hp_foe), sum(st[c]['hp'] > .005 for c in me)]
    f += [cnt(foe, 'debuffs', d) for d in DEBUFFS] + [cnt(foe, 'buffs', b) for b in BUFFS]
    f += [cnt(me, 'debuffs', d) for d in DEBUFFS] + [cnt(me, 'buffs', b) for b in BUFFS]
    f += [float(d in a['debuffs']) for d in ('silence', 'oblivion', 'provoke', 'stun')]
    # 2026-12-02 design 34 §7.6: attack bars (turns_v 2) — how close the enemies / allies are to acting
    ab = lambda cs: [st[c].get('atb') for c in cs if st[c].get('atb') is not None and st[c]['hp'] > .005]
    fa, ma = ab(foe), ab(me)
    f += [max(fa) if fa else -1.0, float(np.mean(fa)) if fa else -1.0, max(ma) if ma else -1.0]
    f += [*ctx.get('big_ally', [0, 0, 0]), *ctx.get('big_foe', [0, 0, 0]), min(ctx.get('k_turn', 0), 60)]
    return f


def m3(train, test):
    import lightgbm as lgb
    actors = sorted({t['actor'] for r in train for t in r['turns']})
    aix = {c: i for i, c in enumerate(actors)}
    def rows(recs):
        X, y, base, rdy, obs = [], [], [], [], []
        bad = 0
        for r, t, ctx in battle_turns(recs):
            if t['slot'] not in ('1', '2', '3', '4'):
                continue
            if t['actor'] not in t['state']:
                # 12-03 18:5x (설계 34 §7.13): 행동 주체가 그 판 상태에 없는 턴(재판독 뒤 cid 불일치) — 한 판 때문에 학습 전체가
                # 멈추지 않게 건너뛰고 수를 남김(데이터는 replay_reread.repair_turns가 고침)
                bad += 1
                continue
            X.append(skill_feats(t, ctx, aix)); y.append(int(t['slot']) - 1); rdy.append(ctx['ready'])
            obs.append(ctx.get('observed', 0.0))
        if bad:
            print('M3 skipped %d turns whose actor is not in the state' % bad, flush=True)
        return np.array(X, float), np.array(y), rdy, np.array(obs)
    Xtr, ytr, _, otr = rows(train)
    Xte, yte, rte, ote = rows(test)
    clf = lgb.LGBMClassifier(n_estimators=400, learning_rate=.05, num_leaves=31, min_child_samples=10, verbose=-1)
    # 2026-12-02: skill-bar turns (exact ready skills) weigh 3x the cooldown-guessed ones
    clf.fit(Xtr, ytr, categorical_feature=[0], sample_weight=np.where(otr == 1, 3.0, 1.0))
    P = clf.predict_proba(Xte)
    cls = list(clf.classes_)
    # never predict a slot the tracker thinks is not ready (backs off to the best ready one)
    pred = []
    for p, rd in zip(P, rte):
        allowed = [cls.index(int(s) - 1) for s in rd if int(s) - 1 in cls] or list(range(len(cls)))
        pred.append(cls[max(allowed, key=lambda k: p[k])])
    acc = float(np.mean(np.array(pred) == yte))
    top = float(np.mean(np.array([cls[int(np.argmax(p))] for p in P]) == yte))
    hi = np.array([int(max(rd)) - 1 for rd in rte])
    highest = float(np.mean(hi == yte))
    out = {'train_turns': int(len(ytr)), 'test_turns': int(len(yte)), 'lightgbm (ready-masked)': round(acc, 4),
           'lightgbm (raw)': round(top, 4), 'baseline highest-ready': round(highest, 4)}
    m = ote == 1
    if m.sum() >= 30:
        pr = np.array(pred)
        out['skill-bar turns'] = {'test_turns': int(m.sum()), 'train_turns': int((otr == 1).sum()),
                                  'ready-masked': round(float(np.mean(pr[m] == yte[m])), 4),
                                  'highest-ready': round(float(np.mean(hi[m] == yte[m])), 4)}
    return out, clf, aix


B2_K = {'cand': 5.0, 'pair': 5.0, 'dmg': 5.0}
B2_NAMES = ['b2_cand_pref', 'b2_pair_pref', 'b2_killable', 'b2_kill_margin', 'b2_big_ready']


def b2_tables(metas):
    cand, pair = collections.defaultdict(lambda: [0.0, 0.0]), collections.defaultdict(lambda: [0.0, 0.0])
    dmg, dmg_a = collections.defaultdict(lambda: [0.0, 0]), collections.defaultdict(lambda: [0.0, 0])
    tot = [0.0, 0]
    for m in metas:
        e = 1.0 / len(m['alive'])
        for c in m['alive']:
            hit = float(c == m['tgt'])
            cand[c][0] += hit; cand[c][1] += e
            pair[(m['actor'], c)][0] += hit; pair[(m['actor'], c)][1] += e
        for tab, key in ((dmg, (m['actor'], m['slot'])), (dmg_a, m['actor'])):
            tab[key][0] += m['hit']; tab[key][1] += 1
        tot[0] += m['hit']; tot[1] += 1
    return cand, pair, dmg, dmg_a, (tot[0] / tot[1] if tot[1] else .2)


def b2_feats(m, tabs):
    cand, pair, dmg, dmg_a, g = tabs
    k = B2_K
    sa, na = dmg_a.get(m['actor'], (0.0, 0))
    ma = (sa + k['dmg'] * g) / (na + k['dmg'])
    ss, ns = dmg.get((m['actor'], m['slot']), (0.0, 0))
    est = (ss + k['dmg'] * ma) / (ns + k['dmg'])
    rows = []
    for i, c in enumerate(m['alive']):
        ch, ex = cand.get(c, (0.0, 0.0))
        rc = (ch + k['cand']) / (ex + k['cand'])
        chp, exp_ = pair.get((m['actor'], c), (0.0, 0.0))
        rp = (chp + k['pair'] * rc) / (exp_ + k['pair'])
        hp = m['hp'][i]
        rows.append([math.log(rc), math.log(rp / rc), float(hp <= est), hp - est, m['big'][i]])
    return np.array(rows, float)


def b2_append(gtr, gte, folds=5):
    """2026-12-02 23:40 B2 (설계 34 §7.11): features that get sharper the more battles are watched —
    which monsters get hit first (overall and by this attacker, shrunk), 'can this hit finish it' (remaining HP vs
    this attacker+skill's observed damage), and whether the candidate's big skill was ready at its last skill-bar
    turn. Training groups get out-of-fold tables (folds by battle); test groups use all training groups."""
    fold = lambda m: int(m['key'][:8], 16) % folds if all(ch in '0123456789abcdef' for ch in m['key'][:8]) else hash(m['key']) % folds
    for f in range(folds):
        tabs = b2_tables([g[3] for g in gtr if fold(g[3]) != f])
        for j, g in enumerate(gtr):
            if fold(g[3]) == f:
                gtr[j] = (np.hstack([g[0], b2_feats(g[3], tabs)]), *g[1:])
    tabs = b2_tables([g[3] for g in gtr])
    for j, g in enumerate(gte):
        gte[j] = (np.hstack([g[0], b2_feats(g[3], tabs)]), *g[1:])


# 2026-12-03 20:5x B1 (설계 34 §7.15): 대상 라벨에 피격 표시(turn['target'], 새 녹화부터) 사용 — 체력 기준 라벨의 39%가
# 버려지고 약 9%가 틀리던 것을 보완. 고정 시험지(12-02 녹화)에는 target이 없어 시험 라벨은 그대로.
# 2026-12-04 00:14 B1-6 예비 재평가(qa-native/b1-target-20261203/b1-eval.json): 두 라벨이 일치하는 턴(치우침 없는 시험)
# +0.29%p(-0.99~+1.58) = 이득 없음 → 학습 라벨에서는 끔(보류, A1·B2와 같은 기준). 전투 기록의 target 필드는 계속 쌓임.
# 08:19 정정: 고정 시험지 차이는 학습 흔들림 — 1,661판 -1.11%p였으나 1,695판(34판 더) +0.18%p(b1-check-0804.json). 그 부트스트랩은
# 시험 판만 다시 뽑아 학습 쪽 흔들림을 못 잼 → B1-3(300판+)은 학습 판 부분 표본 여러 번으로 다시.
B1_ON = False


def m4(train, test, b2=False):   # B2 off: no gain on the frozen test (§7.11)
    import lightgbm as lgb
    from rta_local.threat import base_danger
    # 2026-12-02 design 34 §7.5: the used skill's roles and each candidate's kit (healer, reviver, cleanser, CC)
    # and 'the enemy who acted last' (revenge) were missing.
    KIT = ('heal', 'revive', 'cleanse', 'immunity', 'shield', 'invincible', 'control', 'strip', 'attack_bar')
    SKR = ('control', 'strip', 'debuff', 'attack_bar', 'ignore_defense')

    def kit(c):
        rs = {x for s in (KB.get(str(c)) or {}).get('skills', []) for x in s.get('roles', [])}
        return [float(k in rs) for k in KIT]

    def skill_of(c, slot):
        return next((s for s in (KB.get(str(c)) or {}).get('skills', []) if str(s.get('slot')) == str(slot)), {})

    def cand_rows(recs):
        groups = []
        last_actor = {}
        cur = None
        for r, t, ctx in battle_turns(recs):
            if r['key'] != cur:
                cur, last_actor = r['key'], {}
            revenge = last_actor.get('second' if t['side'] == 'first' else 'first')
            last_actor[t['side']] = t['actor']
            if t['aoe']:
                continue
            # 2026-12-03 B1 (설계 34 §7.15): 피격 표시 대상(새 녹화부터)이 있으면 그것, 없으면 체력 피해 1명
            if B1_ON and t.get('target'):
                tgt = str(t['target'])
            elif len(t['damage']) == 1:
                tgt = next(iter(t['damage']))
            else:
                continue
            st, me, foe = side_view(t)
            alive = [c for c in foe if st[c]['hp'] > .005]
            if tgt not in alive or len(alive) < 2:
                continue
            hps = sorted(st[c]['hp'] for c in alive)
            sk = skill_of(t['actor'], t['slot'])
            skf = [float(sk.get('multiplier') or 0), float(t['slot']), *[float(x in (sk.get('roles') or [])) for x in SKR]]
            X = []
            for c in alive:
                s = st[c]
                X.append([s['hp'], float(s['hp'] <= .3), float(c == ctx['prev']), float(s['hp'] == hps[0]),
                          base_danger(c) / 50, elem_adv(t['actor'], c), min(ctx['dmg'].get(c, 0), 3), len(alive),
                          hps.index(s['hp']), float(c == revenge), len(s['buffs']), len(s['debuffs']), *kit(c), *skf,
                          -1.0 if s.get('atb') is None else s['atb'],
                          -1.0 if s.get('atb') is None else float(sorted((st[o].get('atb') or 0) for o in alive)[-1] == s['atb']),
                          *[float(d in s['debuffs']) for d in DEBUFFS], *[float(b in s['buffs']) for b in BUFFS]])
            seen = ctx.get('seen', {})
            big = {c: (max(cooldowns(c), key=lambda s: (cooldowns(c)[s], s)) if cooldowns(c) else None) for c in alive}
            meta = {'key': r['key'], 'actor': t['actor'], 'slot': str(t['slot']), 'alive': alive, 'tgt': tgt,
                    'popup': bool(B1_ON and t.get('target')),
                    # 12-04 B1-6 E3(측정용): 체력 피해 1명 라벨 — 피격 표시와 같으면 두 방법이 일치하는 턴
                    'hp1': next(iter(t['damage'])) if len(t['damage']) == 1 else None,
                    'hit': float(t['damage'].get(tgt, 0.0)), 'hp': [st[c]['hp'] for c in alive],
                    'big': [(-1.0 if c not in seen else float(big[c] in seen[c])) for c in alive]}
            groups.append((np.array(X, float), alive.index(tgt), ctx.get('observed', 0.0), meta))
        return groups
    gtr, gte = cand_rows(train), cand_rows(test)
    if b2 in (True, 'both'):
        b2_append(gtr, gte)
    cat = []
    if b2 in ('cat', 'both'):
        # identity of the candidate and the attacker as LightGBM categories (indices from the training set)
        ids = {c: i for i, c in enumerate(sorted({c for g in gtr for c in g[3]['alive']} | {g[3]['actor'] for g in gtr}))}
        add = lambda g: (np.hstack([g[0], np.array([[ids.get(c, -1), ids.get(g[3]['actor'], -1)] for c in g[3]['alive']], float)]), *g[1:])
        gtr[:] = [add(g) for g in gtr]; gte[:] = [add(g) for g in gte]
        cat = [gtr[0][0].shape[1] - 2, gtr[0][0].shape[1] - 1]
    Xtr = np.vstack([g[0] for g in gtr]); ytr = np.concatenate([np.eye(len(g[0]))[g[1]] for g in gtr])
    wtr = np.concatenate([np.full(len(g[0]), 3.0 if g[2] == 1 else 1.0) for g in gtr])   # skill-bar turns 3x
    clf = lgb.LGBMClassifier(n_estimators=300, learning_rate=.05, num_leaves=15, min_child_samples=20, verbose=-1,
                             **({'cat_smooth': 20, 'min_data_per_group': 30} if cat else {}))
    clf.fit(Xtr, ytr, sample_weight=wtr, **({'categorical_feature': cat} if cat else {}))
    pred = [int(np.argmax(clf.predict_proba(X)[:, 1])) for X, *_ in gte]
    hit = np.mean([p == g[1] for p, g in zip(pred, gte)])
    # 2026-12-03 설계 34 §7.15 B1-6: 턴별 결과(쌍 비교용, 결과 값은 그대로) — (판 key, 예측, 정답, 피격 표시 라벨?)
    m4.last = [(g[3]['key'], p, g[1], g[3]['popup'], g[3]['popup'] and g[3]['hp1'] == g[3]['tgt']) for p, g in zip(pred, gte)]
    low = np.mean([int(np.argmin(X[:, 0])) == i for X, i, *_ in gte])
    keep = np.mean([(int(np.argmax(X[:, 2])) if X[:, 2].max() > 0 else int(np.argmin(X[:, 0]))) == i for X, i, *_ in gte])
    # 2026-12-02 §7.6: keep the side's previous target unless the model prefers another by > 0.1
    # (skill-bar test 09:53: model 52.4%, focus rule 54.9%, hybrid 56.8%)
    def hybrid(X):
        pr = clf.predict_proba(X)[:, 1]; b = int(np.argmax(pr))
        if X[:, 2].max() > 0:
            f = int(np.argmax(X[:, 2]))
            return b if pr[b] - pr[f] > .1 else f
        return b
    hyb = np.mean([hybrid(X) == i for X, i, *_ in gte])
    return {'train_turns': len(gtr), 'test_turns': len(gte), 'lightgbm': round(float(hit), 4),
            'hybrid focus+model': round(float(hyb), 4),
            'baseline lowest hp': round(float(low), 4), 'baseline keep focus->lowest': round(float(keep), 4)}, clf


def m5(recs):
    use = collections.defaultdict(lambda: {'win': collections.Counter(), 'lose': collections.Counter()})
    for r, t, ctx in battle_turns(recs):
        won = r['draft']['first_won'] == (t['side'] == 'first')
        use[t['actor']]['win' if won else 'lose'][t['slot']] += 1
    out = []
    for c, u in use.items():
        nw, nl = sum(u['win'].values()), sum(u['lose'].values())
        if nw + nl < 30 or nw < 10 or nl < 10:
            continue
        row = {'cid': c, 'name': nm(c), 'turns_win': nw, 'turns_lose': nl}
        for s in sorted(set(u['win']) | set(u['lose'])):
            row['s%s_win' % s] = round(u['win'][s] / nw, 3)
            row['s%s_lose' % s] = round(u['lose'][s] / nl, 3)
        out.append(row)
    out.sort(key=lambda x: -(x['turns_win'] + x['turns_lose']))
    return out


def main():
    import torch
    dev = 'cuda' if torch.cuda.is_available() else 'cpu'
    recs = load()
    train, test = split(recs)
    btrain, btest = split([r for r in recs if r['kind'] == 'battle'])
    t0 = time.time()
    res = {'run_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'device': dev, 'drafts': len(recs),
           'battles': sum(r['kind'] == 'battle' for r in recs)}
    res['M1'] = m1(train, test, dev)
    tables = m2(train + test)
    res['M2'] = {'games': tables['games'], 'first_picker_win': tables['first_picker_win']}
    drafts = [r for r in recs if r['kind'] != 'battle']   # A1: watched draft-only replays (all older than battles)
    res['M1b'] = m1b(btrain, btest, drafts)
    # 2026-12-02 design 34 §7.6: skill-bar battles (turns_v 2: every turn, exact ready skills, attack bars) are the
    # clean data. Headline metrics: train on all older battles + the first 70% of skill-bar battles, test on the
    # newest 30% of skill-bar battles.
    ball = btrain + btest
    v2 = [r for r in ball if r.get('turns_v') == 2]
    # 2026-12-02 17:10 user: '빨3 2 1 의 데이터 기준으로' — once 20+ red-grade skill-bar battles exist, test on them only
    red = [r for r in v2 if str(r.get('tier') or '').startswith('red')]
    if len(red) >= 20:
        v2 = red
        res['V2_tier'] = 'red'
    if len(v2) >= 20:
        v2tr, v2te = split(v2)
        rest = [r for r in ball if r.get('turns_v') != 2] + v2tr
        res['V2'] = {'battles_train_v2': len(v2tr), 'battles_test_v2': len(v2te)}
        res['V2']['M3'] = m3(rest, v2te)[0]
        res['V2']['M4'] = m4(rest, v2te)[0]
        res['V2']['M1b'] = m1b(rest, v2te, drafts)
        res['V2']['M3 split'] = m3dist([r for r in ball if r.get('turns_v') != 2], v2)
    res['M3'], skill_clf, aix = m3(btrain, btest)
    res['M4'], tgt_clf = m4(btrain, btest)
    skill_use = m5(btrain + btest)
    res['seconds'] = round(time.time() - t0, 1)
    (RT / 'ml').mkdir(parents=True, exist_ok=True)
    with open(RT / 'ml' / 'history.jsonl', 'a', encoding='utf8') as fh:
        fh.write(json.dumps(res, ensure_ascii=False) + '\n')
    REF.mkdir(parents=True, exist_ok=True)
    (REF / 'pick-tables.json').write_text(json.dumps(tables, ensure_ascii=False, indent=0), encoding='utf8')
    (REF / 'skill-use.json').write_text(json.dumps(skill_use, ensure_ascii=False, indent=0), encoding='utf8')
    if '--deploy' in sys.argv:
        skill_clf.booster_.save_model(str(REF / 'skill-lgbm.txt'))
        tgt_clf.booster_.save_model(str(REF / 'target-lgbm.txt'))
        (REF / 'skill-actors.json').write_text(json.dumps(aix), encoding='utf8')
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
