"""Design 34 D1: which draft data actually predicts RTA winners? Read-only.

Teams: (a) 심판자3 spectator replays (data-runtime/replay-drafts.jsonl, 1,150 matches, fielded = not banned)
       (b) 옥절 matches with a ban record (our five minus the monster the opponent banned if known, their five minus
           our ban) — outcome data from 옥절 only (user rule 2026-11-25).
Per data source (Lucksack captures in data-reference/lucksack-*/stats.json) team-difference features:
  VS   sum over our x their of vs(x, y)          (matchup)
  SYN  sum over our pairs of synergy             (duo)
  BASE sum of shrunk solo win-rate deltas
  POP  sum of popularity (log pick rate)
Single-feature AUC and a 5-fold logistic (VS+SYN+BASE+POP) AUC per source. Prints fitted weights.
  .venv\\Scripts\\python.exe -X utf8 tools\\claude\\draft_model_fit.py
"""
import collections
import glob
import itertools
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from rta_local.meta_stats import MetaStats  # noqa: E402


def sources():
    out = {}
    for p in sorted(glob.glob(os.path.join(ROOT, 'data-reference', 'lucksack-*', 'stats.json'))):
        with open(p, encoding='utf-8') as fh:
            meta = json.load(fh)
        if meta.get('summary'):
            out[os.path.basename(os.path.dirname(p))] = MetaStats(meta=meta, own={})
    return out


def replay_games():
    games = []
    with open(os.path.join(ROOT, 'data-runtime', 'replay-drafts.jsonl'), encoding='utf-8') as fh:
        for line in fh:
            r = json.loads(line)
            if r.get('left_result') not in ('win', 'lose'):
                continue
            a = [m['cid'] for m in r['left'] if not m.get('banned')]
            b = [m['cid'] for m in r['right'] if not m.get('banned')]
            if len(a) == 4 and len(b) == 4:
                games.append((a, b, r['left_result'] == 'win', r.get('at', '')))
    return games


def okjeol_games():
    import csv
    res = {}
    with open(os.path.join(ROOT, 'wa_audit', 'logs', 'okjeol', 'matches.csv'), encoding='utf-8-sig') as fh:
        for r in csv.DictReader(fh):
            res[r['match']] = r['result'] == 'victory'
    ev = collections.defaultdict(list)
    for f in glob.glob(os.path.join(ROOT, 'data-runtime', 'draft-reasons', '*.jsonl')):
        with open(f, encoding='utf-8') as fh:
            for line in fh:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if j.get('account') == 'account2':
                    ev[j['match_id']].append(j)
    games = []
    for m, E in ev.items():
        bans = [e for e in E if e['kind'] == 'ban' and e.get('slots')]
        if m not in res or not bans:
            continue
        b = bans[-1]
        their = [s['id'] for s in b['slots'] if s['id'] != b.get('chosen_id')]
        lead = [e for e in E if e['kind'] == 'leader']
        ours = lead[-1]['final_own'] if lead and lead[-1].get('final_own') else list(b['own'])
        games.append((ours, their, res[m], str(b.get('at'))))
    return games


def feats(S, a, b):
    vs = sum(S.vs(x, y) for x in a for y in b)
    syn = sum(S.synergy(x, y) for x, y in itertools.combinations(a, 2))
    base = sum(S.base(x) for x in a)
    pop = sum(S.popularity(x) for x in a)
    return np.array([vs, syn, base, pop])


def auc(y, s):
    y, s = np.asarray(y), np.asarray(s)
    pos, neg = s[y == 1], s[y == 0]
    return float(((pos[:, None] > neg[None, :]).sum() + .5 * (pos[:, None] == neg[None, :]).sum()) / len(pos) / len(neg))


def fit(X, y, l2=1.0):
    mu, sd = X.mean(0), X.std(0) + 1e-9
    Z = np.hstack([np.ones((len(X), 1)), (X - mu) / sd])
    w = np.zeros(Z.shape[1])
    for _ in range(25):
        p = 1 / (1 + np.exp(-Z @ w))
        g = Z.T @ (p - y) + l2 * np.r_[0, w[1:]]
        H = (Z * (p * (1 - p))[:, None]).T @ Z + l2 * np.diag(np.r_[0, np.ones(len(w) - 1)])
        w -= np.linalg.solve(H, g)
    return w, mu, sd


def evaluate(S, games):
    X = np.array([feats(S, a, b) - feats(S, b, a) for a, b, _, _ in games])
    y = np.array([1.0 if w else 0.0 for _, _, w, _ in games])
    single = {k: round(auc(y, X[:, i]), 3) for i, k in enumerate(('VS', 'SYN', 'BASE', 'POP'))}
    pred = np.zeros(len(y))
    idx = np.arange(len(y))
    for k in range(5):
        te = idx % 5 == k
        w, mu, sd = fit(X[~te], y[~te])
        pred[te] = np.hstack([np.ones((te.sum(), 1)), (X[te] - mu) / sd]) @ w
    w, mu, sd = fit(X, y)
    cover = float(np.mean([S.vs(x, yy) != 0 for a, b, _, _ in games for x in a for yy in b]))
    return single, round(auc(y, pred), 3), dict(zip(('bias', 'VS', 'SYN', 'BASE', 'POP'), np.round(w, 3))), round(cover, 3)


def main():
    rep, ok = replay_games(), okjeol_games()
    print('replay games', len(rep), '| 옥절 games', len(ok))
    for name, S in sources().items():
        for label, games in (('심판자3 리플레이', rep), ('옥절', ok)):
            single, cv, w, cover = evaluate(S, games)
            print('%-22s %-10s 단일 AUC %s | 5겹 로지스틱 AUC %.3f | 상성 데이터 있는 쌍 %.0f%% | 가중치 %s' % (
                name, label, single, cv, 100 * cover, w))


if __name__ == '__main__':
    main()
