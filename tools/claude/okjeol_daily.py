"""옥절(account2) 월드아레나 일일 지표 — 설계 33 '일일 반복 주기'(2026-12-16).

매일 한 번 어제(또는 지정 날짜)의 지표를 계산해 기준과 비교하고, 다음 개선 후보 신호를 보여 준다.
  .venv\\Scripts\\python.exe -X utf8 tools\\claude\\okjeol_daily.py [YYYY-MM-DD] [--no-write]
- 결과 한 줄을 data-runtime/okjeol-kpi-daily.jsonl 에 남긴다(같은 날짜 줄은 바꿔 씀). 그 밖의 파일은 쓰지 않는다.
- 관리자 일일 요약(swmanager/log_archive.py, 설계 38)이 지난 날짜 요약을 만들 때 `section()`을 불러
  data-runtime/daily/daily-날짜.md 에 '옥절 월드아레나 지표' 절을 넣는다(하루 한 번, 실패해도 요약은 그대로).

읽는 것: world-arena.sqlite3(결과), wa-rating.sqlite3(승점), draft-reasons(픽 순서·리더·밴), wa-matchlog(6턴 체력차).
승패 데이터는 옥절만(AGENTS.md 11-25 규칙).

판정 규칙(설계 33 5장): 변경마다 실전 100판 전에는 '진행 중'. 100판이 되면 변경 전 7일과 비교(두 비율 z검정)해
유지/롤백 검토를 표시한다. 하루 30판으로는 판정하지 않는다.
"""
from __future__ import annotations

import collections
import datetime as dt
import glob
import importlib.util
import json
import math
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ACC = 'account2'
OUT = os.path.join(ROOT, 'data-runtime', 'okjeol-kpi-daily.jsonl')

# 승패에 영향을 주는 엔진 변경(설계 33 변경 기록 표). 새 변경을 실전에 넣으면 여기에 한 줄 더한다.
CHANGES = [
    {'at': '2026-12-07 10:43', 'name': 'own_weight 4.5(12-06 19:55) + own_vs 대전 쌍', 'ver': '-'},
    {'at': '2026-12-16 11:37', 'name': '좁은 속성 리더 순위 버그 수정', 'ver': '1.9.17'},
]
JUDGE_N = 100


def _backtest():
    spec = importlib.util.spec_from_file_location('okjeol_draft_backtest',
                                                  os.path.join(ROOT, 'tools', 'claude', 'okjeol_draft_backtest.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def wr(w, n):
    return f"{w}/{n}={w / n:.0%}" if n else '-'


def two_prop(w1, n1, w2, n2):
    if not n1 or not n2:
        return None
    p = (w1 + w2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2)) or 1
    z = (w2 / n2 - w1 / n1) / se
    return z, math.erfc(abs(z) / math.sqrt(2))


def results(db, lo, hi):
    """(at ISO, win) of 옥절 rated results with lo <= day < hi."""
    return [(r[0], r[1] == 'victory') for r in db.execute(
        "select ended, result from rta_matches where account=? and day>=? and day<? and result in ('victory','defeat')"
        " order by ended", (ACC, lo, hi))]


def turn6_big_deficit(match_ids):
    """6번째 우리 턴 체력차(아군 합 − 적 합) < −0.5 인 판 수 / 6턴까지 간 판 수."""
    big = n = 0
    for m in match_ids:
        path = os.path.join(ROOT, 'data-runtime', 'wa-matchlog', f'{m}.jsonl')
        try:
            with open(path, encoding='utf-8') as fh:
                for line in fh:
                    if '"turn": 6,' not in line:
                        continue
                    f = json.loads(line).get('features') or {}
                    if 'ally_hp_sum' in f:
                        n += 1
                        big += f['ally_hp_sum'] - f['enemy_hp_sum'] < -.5
                    break
        except (OSError, ValueError):
            continue
    return big, n


def bh(ps):
    m = len(ps)
    order = sorted(range(m), key=lambda i: ps[i])
    q, prev = [0.0] * m, 1.0
    for r, i in reversed(list(enumerate(order, 1))):
        prev = min(prev, ps[i] * m / r)
        q[i] = prev
    return q


def fisher(a, b, c, d):
    n, r1, c1 = a + b + c + d, a + b, a + c
    def p(x):
        return math.comb(r1, x) * math.comb(n - r1, c1 - x) / math.comb(n, c1)
    p0 = p(a)
    return min(1.0, sum(p(x) for x in range(max(0, c1 - (n - r1)), min(r1, c1) + 1) if p(x) <= p0 * (1 + 1e-9)))


def compute(day):
    from wa_audit.common import name
    d0 = dt.date.fromisoformat(day)
    lo7 = (d0 - dt.timedelta(days=6)).isoformat()
    nxt = (d0 + dt.timedelta(days=1)).isoformat()
    db = sqlite3.connect(f"file:{os.path.join(ROOT, 'data-runtime', 'world-arena.sqlite3')}?mode=ro", uri=True)
    today = results(db, day, nxt)
    week = results(db, lo7, nxt)
    out = {'day': day, 'n': len(today), 'w': sum(w for _, w in today),
           'n7': len(week), 'w7': sum(w for _, w in week)}
    try:
        rdb = sqlite3.connect(f"file:{os.path.join(ROOT, 'data-runtime', 'wa-rating.sqlite3')}?mode=ro", uri=True)
        start = dt.datetime.combine(d0, dt.time()).timestamp()
        pts = [r[0] for r in rdb.execute("select points from rating where account=? and points is not null and at>=? "
                                         "and at<? order by at", (ACC, start, start + 86400))]
        out['points'] = [pts[0], pts[-1]] if pts else None
    except sqlite3.Error:
        out['points'] = None

    bt = _backtest()
    ms = bt.load_matches()
    wk = [m for m in ms if lo7 <= m['day'] <= day]
    for o in ('first', 'second'):
        sub = [m['win'] for m in wk if m['order'] == o]
        out[f'{o}7'] = [sum(sub), len(sub)]
    big, n6 = turn6_big_deficit([m['match'] for m in wk])
    out['t6_big7'] = [big, n6]

    # 리더: 좁은 속성 리더(3마리 미만) 사용 판 — 1.9.17 뒤에는 다른 리더가 없을 때만 나와야 함
    cat = json.load(open(os.path.join(ROOT, 'data-reference', 'swarfarm', 'catalog.json'), encoding='utf8'))
    cat = cat.get('monsters', cat)
    narrow = 0
    for f in glob.glob(os.path.join(ROOT, 'data-runtime', 'draft-reasons', f"{day.replace('-', '')}.jsonl")):
        with open(f, encoding='utf-8') as fh:
            for line in fh:
                if '"leader"' not in line or ACC not in line:
                    continue
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                team = [str(x) for x in j.get('final_own') or []]
                if j.get('kind') != 'leader' or len(team) != 4:
                    continue
                ls = (cat.get(str(j.get('leader'))) or {}).get('leader_skill') or {}
                if ls.get('area') == 'Element' or ls.get('element'):
                    cov = sum((cat.get(t) or {}).get('element') == ls.get('element') for t in team)
                    others = [t for t in team if t != str(j.get('leader'))
                              and ((cat.get(t) or {}).get('leader_skill') or {}).get('area') in ('General', 'Arena')
                              and not ((cat.get(t) or {}).get('leader_skill') or {}).get('element')]
                    narrow += cov < 3 and bool(others)
    out['narrow_leader'] = narrow

    # 변경별 진행: 변경 뒤 판 / 변경 전 7일 기준
    out['changes'] = []
    for c in CHANGES:
        at = c['at'].replace(' ', 'T')
        cday = c['at'][:10]
        before = results(db, (dt.date.fromisoformat(cday) - dt.timedelta(days=7)).isoformat(), cday)
        utc = (dt.datetime.fromisoformat(at) - dt.timedelta(hours=9)).isoformat()   # ended is UTC ISO
        after = [(e, w) for e, w in results(db, cday, nxt) if e >= utc]
        bw, bn, aw, an = sum(w for _, w in before), len(before), sum(w for _, w in after), len(after)
        t = two_prop(bw, bn, aw, an)
        status = ('진행 중' if an < JUDGE_N else
                  ('유지(유의하게 좋아짐)' if t and t[0] > 0 and t[1] < .05 else
                   '롤백 검토(유의하게 나빠짐)' if t and t[0] < 0 and t[1] < .05 else '차이 없음 — 유지, 다음 변경 가능'))
        out['changes'].append({**c, 'before': [bw, bn], 'after': [aw, an],
                               'z': round(t[0], 2) if t else None, 'p': round(t[1], 3) if t else None, 'status': status})

    # 다음 개선 후보 신호(14일): 상대 남긴 몬스터·후픽 상대 첫 픽, BH 보정
    lo14 = (d0 - dt.timedelta(days=13)).isoformat()
    recent = [m for m in ms if lo14 <= m['day'] <= day]
    sig = []
    for label, rows in (('상대 남김', [(e, m['win']) for m in recent for e in set(m['left'])]),
                        ('후픽 상대 첫 픽', [(m['opp5'][0], m['win']) for m in recent if m['order'] == 'second']),
                        ('우리 출전', [(x, m['win']) for m in recent for x in set(m['ours'])])):
        g = collections.defaultdict(list)
        for k, v in rows:
            g[k].append(v)
        tot_w, tot_n = sum(v for _, v in rows), len(rows)
        keys = [k for k in g if len(g[k]) >= 10]
        ps = [fisher(sum(g[k]), len(g[k]) - sum(g[k]), tot_w - sum(g[k]), tot_n - len(g[k]) - (tot_w - sum(g[k])))
              for k in keys]
        for k, p, q in sorted(zip(keys, ps, bh(ps)), key=lambda t: t[1])[:3]:
            sig.append({'kind': label, 'id': k, 'name': name(k), 'w': sum(g[k]), 'n': len(g[k]),
                        'p': round(p, 4), 'q': round(q, 3), 'tests': len(keys)})
    out['signals'] = sig
    return out


def lines(r):
    def pair(v):
        return wr(v[0], v[1]) if v else '-'
    pts = r.get('points')
    out = ['## 옥절 월드아레나 지표 (설계 33 일일 주기)', '',
           f"- 오늘 {wr(r['w'], r['n'])} · 7일 {wr(r['w7'], r['n7'])}"
           + (f" · 승점 {pts[0]} → {pts[1]} ({pts[1] - pts[0]:+d}, 목표 1200)" if pts else ''),
           f"- 7일 선픽 {pair(r['first7'])} · 후픽 {pair(r['second7'])} · 6턴 크게 뒤짐 {pair(r['t6_big7'])}",
           f"- 좁은 속성 리더(다른 리더 있는데 사용) {r['narrow_leader']}판 — 1.9.17 뒤 0이어야 함"]
    for c in r['changes']:
        out.append(f"- 변경 {c['at']} {c['name']}: 뒤 {pair(c['after'])} / 전 7일 {pair(c['before'])}"
                   + (f" (z {c['z']:+.2f}, p {c['p']})" if c['z'] is not None else '') + f" → **{c['status']}**")
    if r['signals']:
        out.append('- 다음 후보 신호(14일, BH q<0.10만 후보로 검토; 나머지는 관찰):')
        for s in r['signals']:
            mark = ' ← 후보' if s['q'] < .10 else ''
            out.append(f"  - {s['kind']} {s['name']}: {wr(s['w'], s['n'])} (p {s['p']}, q {s['q']}, {s['tests']}개 비교){mark}")
    out.append('- 후보는 `tools/claude/okjeol_draft_backtest.py`로 시간 분리 게이트를 거친 뒤에만 엔진에 넣는다.')
    return out + ['']


def write(r):
    rows = []
    if os.path.exists(OUT):
        with open(OUT, encoding='utf-8') as fh:
            rows = [x for x in fh if x.strip() and json.loads(x).get('day') != r['day']]
    rows.append(json.dumps(r, ensure_ascii=False) + '\n')
    rows.sort(key=lambda x: json.loads(x)['day'])
    tmp = OUT + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        fh.writelines(rows)
    os.replace(tmp, OUT)


def section(day, save=True):
    """swmanager.log_archive 일일 요약용: 마크다운 줄 목록(계산 실패 시 예외 — 호출 쪽에서 잡음)."""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    r = compute(day)
    if save:
        write(r)
    return lines(r)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    day = args[0] if args else (dt.date.today() - dt.timedelta(days=1)).isoformat()
    print('\n'.join(section(day, save='--no-write' not in sys.argv)))


if __name__ == '__main__':
    main()
