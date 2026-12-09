"""Learn how much each battle feature moves the win chance (design 25 §15.2, P4; 2026-11-25).

User: "추후에 몬스터들 데이터들이 넘어올건데 그거랑 가중치 잘 매길수있도록 기초를 잘 다져놔야해요".
Input: data-runtime/wa-matchlog/*.jsonl — snapshots (every own turn, `features` from
rta_local/power.py) + one result line per match (victory / defeat, written at the result screen).
Model: L2 logistic regression, standardised features, every snapshot labelled with its match result;
validation by leave-one-match-out (snapshots of one match never train its own prediction).
Output: docs/design/power-weights-report.md (coefficients = win-chance direction per feature, how well
the current power balance alone predicts results, and suggested status weight changes) and, only
with >= MIN_MATCHES results, data-reference/power-weights.candidate.json for a person to review —
the live data-reference/power-weights.json is never overwritten here.
Usage: .venv/Scripts/python.exe tools/fit_power_weights.py [--min 50]
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MIN_MATCHES = 50


def load():
    # User 2026-11-25: only 옥절 (account2, best runes) results train weights; 다에·희옥 differ in runes.
    from rta_local.weights import outcome_accounts
    keep = set(outcome_accounts())
    rows = []
    for path in sorted((ROOT / 'data-runtime/wa-matchlog').glob('*.jsonl')):
        lines = [json.loads(l) for l in path.read_text(encoding='utf8').splitlines() if l.strip()]
        if not any(l.get('account') in keep for l in lines):
            continue
        result = next((l['result'] for l in reversed(lines) if l.get('result') in ('victory', 'defeat')), None)
        if result is None:
            continue
        for l in lines:
            if 'features' in l:
                rows.append((path.stem, 1 if result == 'victory' else 0, l['features']))
    return rows


def fit(X, y, l2=1.0, steps=3000, lr=0.1):
    wv = np.zeros(X.shape[1])
    b = 0.0
    for _ in range(steps):
        p = 1 / (1 + np.exp(-(X @ wv + b)))
        g = X.T @ (p - y) / len(y) + l2 * wv / len(y)
        wv -= lr * g
        b -= lr * float(np.mean(p - y))
    return wv, b


def auc(scores, y):
    pos = [s for s, t in zip(scores, y) if t == 1]
    neg = [s for s, t in zip(scores, y) if t == 0]
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def main(min_matches=MIN_MATCHES):
    rows = load()
    matches = sorted({m for m, _, _ in rows})
    report = ['# 파워밸런스 가중치 학습 보고서', '', '자동 생성: tools/fit_power_weights.py (설계 25 §15.2).', '',
              '- 결과가 있는 경기 %d판, 스냅샷 %d개' % (len(matches), len(rows))]
    out = ROOT / 'docs/design/power-weights-report.md'
    if len(matches) < 5:
        report.append('- 경기가 5판 미만이라 학습하지 않음(기록이 쌓이면 다시 실행).')
        out.write_text('\n'.join(report) + '\n', encoding='utf-8')
        return report
    names = sorted({k for _, _, f in rows for k in f})
    X = np.array([[f.get(k, 0.0) for k in names] for _, _, f in rows], float)
    y = np.array([t for _, t, _ in rows], float)
    mu, sd = X.mean(0), X.std(0) + 1e-9
    Z = (X - mu) / sd
    groups = np.array([m for m, _, _ in rows])
    held = np.zeros(len(y))
    for m in matches:
        tr = groups != m
        wv, b = fit(Z[tr], y[tr])
        held[~tr] = 1 / (1 + np.exp(-(Z[~tr] @ wv + b)))
    wv, b = fit(Z, y)
    acc = float(np.mean((held > .5) == (y == 1)))
    base = auc(list(X[:, names.index('power_balance')]), list(y)) if 'power_balance' in names else None
    report += ['- 경기 단위 교차검증 정확도(스냅샷): %.3f, 학습 모델 AUC %.3f' % (acc, auc(list(held), list(y)) or float('nan')),
               '- 현재 파워밸런스 점수 하나만의 AUC: %s' % ('%.3f' % base if base is not None else '-'), '',
               '| 특징 | 계수(표준화, +면 승리 쪽) |', '|---|---|']
    for k, c in sorted(zip(names, wv), key=lambda x: -abs(x[1])):
        report.append('| %s | %+.3f |' % (k, c))
    if len(matches) >= min_matches:
        from rta_local.weights import table, DEFAULTS
        cand = json.loads(json.dumps(table() or DEFAULTS))
        status = cand.setdefault('status', {})
        for k, c in zip(names, wv):
            if k.startswith('enemy_') and k[6:] in status:
                # enemy status that wins us games -> less threat; loses games -> more (bounded nudges)
                cur = status[k[6:]].get('threat', 0)
                status[k[6:]]['threat'] = round(cur - max(-3, min(3, c * 3)), 2)
        cand.update(source='fit_power_weights %d matches' % len(matches), candidate=True)
        (ROOT / 'data-reference/power-weights.candidate.json').write_text(json.dumps(cand, ensure_ascii=False, indent=1), encoding='utf-8')
        report.append('')
        report.append('- 후보 가중치: data-reference/power-weights.candidate.json (사람 확인 후 power-weights.json에 반영)')
    else:
        report.append('')
        report.append('- %d판 미만이라 가중치 후보는 만들지 않음(과적합 방지).' % min_matches)
    out.write_text('\n'.join(report) + '\n', encoding='utf-8')
    return report


if __name__ == '__main__':
    n = int(sys.argv[sys.argv.index('--min') + 1]) if '--min' in sys.argv else MIN_MATCHES
    print('\n'.join(main(n)[:12]))
