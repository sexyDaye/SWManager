"""2026-12-02 21:40 (user: '지금 수집하는 게 효율적이고 제대로 된 우상향 방향으로 가는지 점검'): learning curves.

Fixed test set (the same one train.main uses), training on 25/50/75/100% of the training battles (random subsets,
3 seeds below 100%). If a metric does not rise with more training data, collecting more of the same data will not
move it; the model/features have to change instead.

    .venv-ml/Scripts/python.exe -X utf8 tools/ml/curve.py [--red]
"""
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import train as T  # noqa: E402

FRACS = (.25, .5, .75, 1.0)


def run(tr, te, label):
    rows = []
    for f in FRACS:
        seeds = (0,) if f == 1.0 else (0, 1, 2)
        acc = {}
        for s in seeds:
            sub = tr if f == 1.0 else random.Random(s).sample(tr, int(len(tr) * f))
            sub.sort(key=lambda r: r.get('at') or '')
            m3 = T.m3(sub, te)[0]
            m4 = T.m4(sub, te)[0]
            m1b = T.m1b(sub, te)
            vals = {'M3 skill': m3['lightgbm (ready-masked)'], 'M3 base': m3['baseline highest-ready'],
                    'M4 target': m4['lightgbm'], 'M4 focus': m4['baseline keep focus->lowest']}
            for k in ('draft only', 'after 12 turns'):
                if k in m1b:
                    vals['win ' + k] = m1b[k]['logistic']['acc']
                    vals['winAUC ' + k] = m1b[k]['logistic']['auc']
            for k, v in vals.items():
                acc.setdefault(k, []).append(v)
        rows.append((f, len(sub), {k: round(sum(v) / len(v), 4) for k, v in acc.items()}))
        print(label, f, len(sub), rows[-1][2], flush=True)
    return rows


def main():
    recs = T.load()
    b = [r for r in recs if r['kind'] == 'battle']
    out = {'run_at': time.strftime('%Y-%m-%d %H:%M:%S')}
    tr, te = T.split(b)
    out['all'] = run(tr, te, 'all')
    v2 = [r for r in b if r.get('turns_v') == 2 and str(r.get('tier') or '').startswith('red')]
    if len(v2) >= 20:
        v2tr, v2te = T.split(v2)
        rest = [r for r in b if r.get('turns_v') != 2]
        # the red test set is small: vary only the amount of OLD data, then the red train part
        out['red: old data share'] = run(rest + v2tr, v2te, 'red')
    p = T.RT / 'ml' / 'curve.jsonl'
    with open(p, 'a', encoding='utf8') as fh:
        fh.write(json.dumps(out, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
