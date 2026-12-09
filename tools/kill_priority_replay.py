"""Offline comparison for design 26: past opponent drafts, kill order by the current danger (design 25)
vs the design 26 default kill priority. Read only; writes docs/design/kill-priority-replay.md.

Input: data-runtime/challenge/draft-history.jsonl (opponent 5 picks; our ban removed -> 4 enemies).
For each match: the first target and full order under both models; counts how often the first target
changes, which monsters move up/down most, and the first target's dealer tier / reviver share.
"""
import collections
import json
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rta_local import threat as T  # noqa: E402
from rta_local import weights  # noqa: E402


def order(cids, on):
    real = weights.w
    fake = (lambda p, d=None: on if p == 'kill_priority.enabled' else real(p, d))
    with mock.patch.object(T, 'w', side_effect=fake):
        return sorted(cids, key=lambda c: -T.threat(T.EnemyState('e', c)))


def main():
    kp = T.kill_priority()
    names = {c: (e.get('name_ko') or e.get('name')) for c, e in kp.items()}
    rows = []
    for line in (ROOT / 'data-runtime/challenge/draft-history.jsonl').read_text(encoding='utf8').splitlines():
        r = json.loads(line)
        d = r.get('draft') or {}
        opp = [c for c in d.get('opponent') or [] if c != d.get('our_ban')]
        if len(opp) >= 3:
            rows.append((r.get('account'), r.get('result'), opp, order(opp, False), order(opp, True)))
    changed = [r for r in rows if r[3][0] != r[4][0]]
    moves = collections.Counter()
    for *_, old, new in rows:
        for c in old:
            moves[c] += old.index(c) - new.index(c)          # + = killed earlier under design 26
    first_new = collections.Counter(r[4][0] for r in rows)
    first_old = collections.Counter(r[3][0] for r in rows)
    lines = ['# 처치 순서 비교(과거 드래프트 재생) — 설계 26', '',
             '자동 생성: `tools/kill_priority_replay.py`. 상대 5픽에서 우리 밴을 뺀 4마리를 경기 시작 시점(전 스킬 준비) 위협 순으로 정렬.',
             '기존 = 설계 25 위협(딜러 등급·역할 위험도), 새 = 설계 26 기본 점수(`kill_priority.enabled`).', '',
             '- 경기 %d개, **첫 대상이 바뀐 경기 %d개(%.0f%%)**' % (len(rows), len(changed), 100 * len(changed) / max(1, len(rows))), '',
             '## 첫 대상 빈도 (상위 15)', '', '| 몬스터 | 기존 | 새 |', '|---|---|---|']
    for c, _ in (first_new + first_old).most_common(15):
        lines.append('| %s | %d | %d |' % (names.get(c, c), first_old[c], first_new[c]))
    lines += ['', '## 가장 앞당겨진 / 늦춰진 몬스터 (순위 이동 합)', '', '| 몬스터 | 이동 합 | 기본 점수 | 딜러 등급 | 빌드 |', '|---|---|---|---|---|']
    for c, v in moves.most_common(10) + list(reversed(moves.most_common()[-10:])):
        e = kp.get(c, {})
        lines.append('| %s | %+d | %s | %s | %s |' % (names.get(c, c), v, e.get('base'), e.get('dealer_tier'), e.get('build')))
    lines += ['', '## 첫 대상이 바뀐 경기 예 (최대 25)', '', '| 계정 | 결과 | 기존 순서 | 새 순서 |', '|---|---|---|---|']
    for acc, res, _, old, new in changed[:25]:
        lines.append('| %s | %s | %s | %s |' % (acc, res, ' > '.join(names.get(c, c) or c for c in old),
                                                ' > '.join(names.get(c, c) or c for c in new)))
    out = ROOT / 'docs/design/kill-priority-replay.md'
    out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(len(rows), 'matches,', len(changed), 'first-target changes ->', out)


if __name__ == '__main__':
    main()
