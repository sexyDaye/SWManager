"""고정 시험지 — '관전할수록 정확도가 오르나' (사용자 2026-12-02 22:45: "옥절 승률도 중요하지만 가장 중요한 건
관전을 하면 할수록 정확도가 올라가야 한다", 설계 34 §7.10).

문제: history.jsonl의 지표는 매 회차 '가장 최근 30%'로 평가해서 시험 문제가 회차마다 바뀐다 → 오르내림이 데이터
때문인지 시험지 때문인지 구분이 안 된다. curve.py는 한 번 잰 사진일 뿐이다.

방법:
  1. 첫 실행 때 시험 전투를 고정한다(data-runtime/ml/bench-keys.json):
     red = 빨강 스킬바 전투의 가장 최근 30%(스킬), all = 빨강 스킬바가 아닌 전투의 가장 최근 30%(대상·승자).
     빨강 스킬바 전투의 나머지 70%는 학습에 들어간다.
  2. 매 학습 회차: 시험지에 없는 전투 '전부'로 학습 → 같은 시험지로 평가 → bench.jsonl 한 줄
     (x = 학습에 쓴 전투 수 = 누적 관전, y = 정확도).
  3. --seed: 지금 학습 데이터의 25·50·75%(무작위 3회 평균)로도 재서 곡선의 앞부분을 바로 채운다.
  관전이 늘면 x가 커지고, 기울기(100판당 %p)가 '관전할수록 오르나'의 답이다. 평탄한 지표는 데이터가 아니라
  모델·특징을 바꿔야 한다.
시험지는 절대 학습에 쓰지 않는다. 시험 전투의 판독이 나중에 재추출로 바뀔 수는 있다(라벨 품질 개선).

    .venv-ml/Scripts/python.exe -X utf8 tools/ml/bench.py [--seed]
"""
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import train as T  # noqa: E402

KEYS = T.RT / 'ml' / 'bench-keys.json'
# model version on each row: the tab draws the latest one only (a changed model gets its own 25-100% curve, §7.11)
MODEL = 'c2a3'   # 12-02 23:41 'c2': C2 labels (uncertain inferred skills dropped); A1 mono tracked as win_draft_mono
#                  12-03 19:4x 'c2a3': + A3 state features in the K-turn winner model (설계 34 §7.14) — new curve on the tab
OUT = T.RT / 'ml' / 'bench.jsonl'


def is_red_v2(r):
    return r.get('turns_v') == 2 and str(r.get('tier') or '').startswith('red')


def freeze(battles):
    # 12-02 22:50: red skill-bar battles are all recent, so 'newest 30% of everything' swallowed every one of them and
    # the skill model trained on 0 red battles. The general test set therefore comes from the other battles only;
    # red: newest 30% -> test, older 70% -> training (same as train.py V2).
    red = [r for r in battles if is_red_v2(r)]
    rte = T.split(red)[1] if len(red) >= 20 else []
    _, te = T.split([r for r in battles if not is_red_v2(r)])
    keys = {'created': time.strftime('%Y-%m-%d %H:%M:%S'), 'battles_at_creation': len(battles),
            'all': [r['key'] for r in te], 'red': [r['key'] for r in rte]}
    KEYS.write_text(json.dumps(keys, ensure_ascii=False), encoding='utf8')
    return keys


def evaluate(train, test_all, test_red, pool=()):
    out = {}
    m4 = T.m4(train, test_all)[0]
    out.update(target=m4['lightgbm'], target_hybrid=m4['hybrid focus+model'],
               target_focus=m4['baseline keep focus->lowest'], target_turns=m4['test_turns'])
    m1b = T.m1b(train, test_all, pool)
    for name, key in (('win_draft', 'draft only'), ('win12', 'after 12 turns'), ('win_draft_mono', 'draft only (replay mono)')):
        if key in m1b:
            out[name] = m1b[key]['logistic']['acc']
            out[name + '_auc'] = m1b[key]['logistic']['auc']
            out[name + '_n'] = m1b[key]['test']
    if len(test_red) >= 5:
        m3 = T.m3(train, test_red)[0]
        out.update(skill=m3['lightgbm (ready-masked)'], skill_base=m3['baseline highest-ready'],
                   skill_turns=m3['test_turns'])
    return out


def main():
    t0 = time.time()
    recs = T.load()
    battles = [r for r in recs if r['kind'] == 'battle']
    drafts = [r for r in recs if r['kind'] != 'battle']     # A1: watched draft-only replays, sampled with the battles
    keys = json.loads(KEYS.read_text(encoding='utf8')) if KEYS.exists() else freeze(battles)
    k_all, k_red = set(keys['all']), set(keys['red'])
    test_all = [r for r in battles if r['key'] in k_all]
    test_red = [r for r in battles if r['key'] in k_red]
    train = [r for r in battles if r['key'] not in (k_all | k_red)]
    runs = []
    if '--seed' in sys.argv:
        for f in (.25, .5, .75):
            acc = {}
            for s in (0, 1, 2):
                sub = sorted(random.Random(s).sample(train, int(len(train) * f)), key=lambda r: r.get('at') or '')
                dsub = random.Random(100 + s).sample(drafts, int(len(drafts) * f))
                for k, v in evaluate(sub, test_all, test_red, dsub).items():
                    acc.setdefault(k, []).append(v)
            runs.append(('seed %d%%' % round(100 * f), int(len(train) * f), sum(map(is_red_v2, train)) * f,
                         {k: round(sum(v) / len(v), 4) for k, v in acc.items()}, int(len(drafts) * f)))
    runs.append(('cycle', len(train), sum(map(is_red_v2, train)), evaluate(train, test_all, test_red, drafts), len(drafts)))
    with open(OUT, 'a', encoding='utf8') as fh:
        for kind, n, nred, vals, nd in runs:
            row = dict(run_at=time.strftime('%Y-%m-%d %H:%M:%S'), kind=kind, train_battles=n, train_red_v2=round(nred),
                       train_drafts=nd, test_all=len(test_all), test_red=len(test_red), bench=keys['created'], model=MODEL, **vals)
            fh.write(json.dumps(row, ensure_ascii=False) + '\n')
            print(json.dumps(row, ensure_ascii=False), flush=True)
    print('bench done %.0fs' % (time.time() - t0), flush=True)


if __name__ == '__main__':
    main()
