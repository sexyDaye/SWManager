"""설계 34 §7.13 C — 단계별(케이스별) 대응표 평가 (사용자 12-03 15:0x "케이스 바이 케이스로 상세하게 쪼개서", "올바른 방향").

후보 m이 픽 라운드 r에서 보인 상대 몬스터들 V(직전 라운드 묶음 Vlast 포함) 앞에서 얼마나 이기는지:
  L0 역할        (e의 위협 역할 t → m의 대응 역할 a)  δ = (승 − 판/2)/(판 + KR), 쌍마다 평균 (몬스터 달라도 표본 공유)
  L1 쌍          (e → m)                     승률 = (승 + K1·(0.5 + L0)) / (판 + K1)   ← 역할 끄면 0.5
  L2 위치별 쌍    (r, e → m)                  승률 = (승 + K2·L1) / (판 + K2)       ← 판이 적으면 L1을 물려받음
  L3 직전 묶음    (r, Vlast(1~2마리) → m)     승률 = (승 + K3·평균 L2) / (판 + K3)  ← 적으면 L2 평균을 물려받음
  점수 = Σ_{e∈V−Vlast}(L2 − .5) + |Vlast|·(L3 − .5)
비교: 같은 판 양쪽 점수 차 → 승자 예측. 학습 판은 5겹 교차 밖 표로 점수(누수 방지), 시험 = 시간순 최근 25%와 5겹 교차 둘 다.
기준선: Lucksack data_pick 단독, data_pick + 지금 대응표(rwd = L1만, K 20).
사용법: .venv/Scripts/python.exe -X utf8 tools/ml/draft_backoff.py [--roles] [--grid] [--json OUT]
  --roles: L0 역할 층 평가(설계 34 §7.13 D) — 역할 = 엔진 DraftPolicy가 모든 몬스터에 붙이는 위협(threats)·대응(answers)
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools' / 'ml'))
import response_pick as rp  # noqa: E402


def last_round(m, s, r):
    """상대가 라운드 r 직전 라운드에 낸 몬스터(1~2마리)"""
    o = 'second' if s == 'first' else 'first'
    prev = max((rp.ROUND[q['pick_no']] for q in m[o] if rp.ROUND[q['pick_no']] < r), default=None)
    return tuple(sorted(q['cid'] for q in m[o] if rp.ROUND[q['pick_no']] == prev)) if prev else ()


_ROLES = {}


def roles():
    """(위협 역할, 대응 역할) — 엔진 DraftPolicy가 모든 몬스터에 붙이는 것과 같은 값(rta_local.matchups describe)"""
    if not _ROLES:
        from rta_local.policy import DraftPolicy
        from swmanager.skill_catalog import SkillPlanner
        pol = DraftPolicy(SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json'))
        _ROLES['t'] = {c: frozenset(v.threats) for c, v in pol.enemy.items()}
        _ROLES['a'] = {c: frozenset(v.answers) for c, v in pol.own.items()}
    return _ROLES['t'], _ROLES['a']


def role_pairs(e, c, mode='resp'):
    """상대 e의 위협 역할 × 후보 c의 대응 역할 쌍. mode 'resp' = 엔진 RESPONSES가 대응으로 보는 쌍만, 'all' = 모든 쌍"""
    from rta_local.matchups import RESPONSES
    T, A = roles()
    ts, as_ = T.get(e, ()), A.get(c, ())
    if mode == 'all':
        return [(t, a) for t in ts for a in as_]
    return [(t, a) for t in ts for a in as_ if a in RESPONSES.get(t, {})]


class Backoff:
    def __init__(self, matches, k1=20.0, k2=20.0, k3=20.0, kr=50.0, use_roles=False):
        """use_roles: False / 'resp' / 'all' (L0 역할 층의 쌍 범위)"""
        self.k1, self.k2, self.k3, self.kr, self.use_roles = k1, k2, k3, kr, use_roles
        self.p1 = defaultdict(lambda: [0, 0]); self.p2 = defaultdict(lambda: [0, 0]); self.p3 = defaultdict(lambda: [0, 0])
        self.rr = defaultdict(lambda: [0, 0])
        self._pairs, self._l0 = {}, {}
        for m in matches:
            for s, r, c, own, vis, won in rp.decisions(m):
                for e in vis:
                    a = self.p1[(e, c)]; a[0] += 1; a[1] += won
                    b = self.p2[(r, e, c)]; b[0] += 1; b[1] += won
                    for q in self.pairs(e, c):
                        q = self.rr[q]; q[0] += 1; q[1] += won
                vl = last_round(m, s, r)
                if vl:
                    t = self.p3[(r, vl, c)]; t[0] += 1; t[1] += won

    def pairs(self, e, c):
        if not self.use_roles:
            return ()
        k = (e, c)
        if k not in self._pairs:
            self._pairs[k] = role_pairs(e, c, self.use_roles)
        return self._pairs[k]

    def l0(self, e, c):
        """역할 쌍들의 (승률 − .5) 평균(KR 판으로 0쪽으로 줄임). 역할 쌍이 없으면 0"""
        k = (e, c)
        if k not in self._l0:
            ds = []
            for q in self.pairs(e, c):
                n, w = self.rr.get(q, (0, 0))
                ds.append((w - .5 * n) / (n + self.kr))
            self._l0[k] = sum(ds) / len(ds) if ds else 0.0
        return self._l0[k]

    def role_table(self, min_games=200):
        """(위협, 대응) 쌍 승률 — 데이터가 엔진 RESPONSES를 뒷받침하는지 보는 표"""
        return sorted(((t, a, n, round(w / n, 4)) for (t, a), (n, w) in self.rr.items() if n >= min_games),
                      key=lambda x: -x[3])

    def l1(self, e, c):
        n, w = self.p1.get((e, c), (0, 0))
        return (w + self.k1 * (.5 + self.l0(e, c))) / (n + self.k1)

    def l2(self, r, e, c):
        n, w = self.p2.get((r, e, c), (0, 0))
        return (w + self.k2 * self.l1(e, c)) / (n + self.k2)

    def l3(self, r, vl, c):
        prior = sum(self.l2(r, e, c) for e in vl) / len(vl)
        n, w = self.p3.get((r, vl, c), (0, 0))
        return (w + self.k3 * prior) / (n + self.k3)

    def score(self, r, c, vis, vl, levels=3):
        if levels == 0:
            return sum(self.l0(e, c) for e in vis)
        v = 0.0
        for e in vis:
            if levels >= 3 and e in vl:
                continue
            v += (self.l2(r, e, c) if levels >= 2 else self.l1(e, c)) - .5
        if levels >= 3 and vl:
            v += len(vl) * (self.l3(r, vl, c) - .5)
        return v

    def side(self, m, s, levels):
        return sum(self.score(r, c, vis, last_round(m, s, r), levels)
                   for side, r, c, own, vis, won in rp.decisions(m) if side == s)

    def coverage(self, matches, min_games=20):
        cnt = Counter()
        for m in matches:
            for s, r, c, own, vis, won in rp.decisions(m):
                if not vis:
                    continue
                cnt['decisions'] += 1
                cnt['L1'] += any(self.p1.get((e, c), (0, 0))[0] >= min_games for e in vis)
                cnt['L2'] += any(self.p2.get((r, e, c), (0, 0))[0] >= min_games for e in vis)
                vl = last_round(m, s, r)
                cnt['L3'] += bool(vl) and self.p3.get((r, vl, c), (0, 0))[0] >= min_games
        return {k: (round(v / cnt['decisions'], 3) if k != 'decisions' else v) for k, v in cnt.items()}


def evaluate(ms, stats, k=(20.0, 20.0, 20.0), folds=5, kr=50.0, mode='levels'):
    """5겹 교차 AUC + 시간 분할 AUC.
    mode 'levels': data_pick 단독 / +L1 / +L2 / +L3.  mode 'roles': data_pick / +L1 / +역할만·+L1←역할 (RESPONSES 쌍, 모든 쌍)"""
    sides = {}
    for m in ms:
        sides[m['key']] = rp.data_pick(stats, m['first'], m['second']) - rp.data_pick(stats, m['second'], m['first'])

    def rows(test, train):
        T = Backoff(train, *k)
        out = []
        if mode == 'roles':
            R = Backoff(train, *k, kr=kr, use_roles='resp')
            Q = Backoff(train, *k, kr=kr, use_roles='all')
        for m in test:
            if mode == 'roles':
                row = [sides[m['key']], T.side(m, 'first', 1) - T.side(m, 'second', 1)]
                for B in (R, Q):
                    row += [B.side(m, 'first', lv) - B.side(m, 'second', lv) for lv in (0, 1)]
            else:
                row = [sides[m['key']]] + [T.side(m, 'first', lv) - T.side(m, 'second', lv) for lv in (1, 2, 3)]
            out.append((row, m['first_won']))
        return out
    if mode == 'roles':
        names = ['data_pick', '+L1(지금)', '+역할만(대응쌍)', '+L1←역할(대응쌍)', '+역할만(모든쌍)', '+L1←역할(모든쌍)']
    else:
        names = ['data_pick', '+L1(지금)', '+L2 위치별', '+L3 직전 묶음']
    cols = {n: [0] if i == 0 else [0, i] for i, n in enumerate(names)}
    res = {}
    # 5겹 교차(바깥) — 각 겹의 시험 행은 나머지 겹 표로, 로지스틱 학습 행은 그 안에서 다시 겹 밖 표로
    oof = {n: [] for n in names}
    for f in range(folds):
        test = [m for m in ms if rp.fold(m['key'], folds) == f]
        train = [m for m in ms if rp.fold(m['key'], folds) != f]
        tr = []
        for g in range(folds):
            tr += rows([m for m in train if rp.fold(m['key'] + '#', folds) == g],
                       [m for m in train if rp.fold(m['key'] + '#', folds) != g])
        te = rows(test, train)
        for n, c in cols.items():
            fit = rp.logistic([[r[i] for i in c] for r, _ in tr], [y for _, y in tr])
            p = fit([[r[i] for i in c] for r, _ in te])
            oof[n] += list(zip(p, [y for _, y in te]))
    res['cv5'] = {n: round(rp.auc([p for p, _ in v], [y for _, y in v]), 4) for n, v in oof.items()}
    # 시간 분할: 오래된 75% 학습 → 최근 25% 시험
    cut = int(len(ms) * .75)
    train, test = ms[:cut], ms[cut:]
    tr = []
    for g in range(folds):
        tr += rows([m for m in train if rp.fold(m['key'], folds) == g], [m for m in train if rp.fold(m['key'], folds) != g])
    te = rows(test, train)
    res['time'] = {}
    for n, c in cols.items():
        fit = rp.logistic([[r[i] for i in c] for r, _ in tr], [y for _, y in tr])
        p = fit([[r[i] for i in c] for r, _ in te])
        res['time'][n] = round(rp.auc(list(p), [y for _, y in te]), 4)
    if mode == 'roles':
        full = Backoff(ms, *k, kr=kr, use_roles='resp')
        res['role_pairs_resp'] = full.role_table(200)
        res['role_cover'] = round(sum(bool(full.pairs(e, c)) for m in ms for _, _, c, _, vis, _ in rp.decisions(m) for e in vis)
                                  / max(1, sum(len(vis) for m in ms for _, _, _, _, vis, _ in rp.decisions(m))), 3)
    else:
        res['coverage_20'] = Backoff(ms, *k).coverage(ms, 20)
    res['matches'] = len(ms)
    res['k'] = k
    res['kr'] = kr
    res['mode'] = mode
    return res


def main():
    rp.low_priority()
    ms = rp.load()
    stats = rp.lucksack()
    mode = 'roles' if '--roles' in sys.argv else 'levels'
    out = {'base': evaluate(ms, stats, mode=mode)}
    print(json.dumps({k: v for k, v in out['base'].items() if k != 'role_pairs_resp'}, ensure_ascii=False), flush=True)
    if '--grid' in sys.argv:
        out['grid'] = {}
        for k2 in (10.0, 20.0, 50.0):
            for k3 in (10.0, 20.0, 50.0):
                r = evaluate(ms, stats, (20.0, k2, k3))
                out['grid']['%g/%g' % (k2, k3)] = {'cv5': r['cv5'], 'time': r['time']}
                print(k2, k3, json.dumps(r['cv5'], ensure_ascii=False), json.dumps(r['time'], ensure_ascii=False), flush=True)
    if '--json' in sys.argv:
        Path(sys.argv[sys.argv.index('--json') + 1]).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf8')


if __name__ == '__main__':
    main()
