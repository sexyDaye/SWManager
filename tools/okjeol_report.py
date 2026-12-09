"""Per-match World Arena report for one account (default account2 / 옥절), read-only.

2026-11-24 user: "옥절계정은 … 옥3을 목표로 매판매판 모니터링하고 피드백해서 … 엔진을 개선".
Writes docs/okjeol/<day>.md: every match (first/second pick, our 5, their 5, our ban, the
ban on us, leader, result) and the day's summary next to the 7-day baseline.
Runs at idle priority so a live match is never slowed down.

Usage: python -X utf8 tools/okjeol_report.py [YYYY-MM-DD] [account]
"""
import collections
import ctypes
import datetime
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))


def low_priority():
    try:
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x40)
    except Exception:
        pass


def rows(account, since):
    db = sqlite3.connect(os.path.join(ROOT, 'data-runtime', 'world-arena.sqlite3'))
    return db.execute('select id,day,result,ended from rta_matches where account=? and day>=? order by ended',
                      (account, since)).fetchall()


def main(day=None, account='account2'):
    import analyze_world_arena as A
    day = day or datetime.date.today().isoformat()
    since = (datetime.date.fromisoformat(day) - datetime.timedelta(days=7)).isoformat()
    nm = A.names()
    name = lambda x: (nm.get(str(x)) or {}).get('name', str(x)) if x else '-'
    matches = []
    for mid, d, result, ended in rows(account, since):
        folder = os.path.join(A.EVID, mid)
        if not os.path.isdir(folder):
            continue
        m = A.rebuild(folder)
        m.update(result=result, day=d, ended=ended)
        matches.append(m)
    today = [m for m in matches if m['day'] == day]
    before = [m for m in matches if m['day'] < day]
    win = lambda ms: (sum(m['result'] == 'victory' for m in ms), len(ms))
    pct = lambda w, n: f'{w}/{n} ({100 * w / n:.0f}%)' if n else '-'
    side = lambda ms, v: [m for m in ms if m.get('first_pick') is v]
    lines = [f'# {account} 월드아레나 {day}', '',
             f'- 오늘 {pct(*win(today))} · 선픽 {pct(*win(side(today, True)))} · 후픽 {pct(*win(side(today, False)))}',
             f'- 직전 7일 {pct(*win(before))} · 선픽 {pct(*win(side(before, True)))} · 후픽 {pct(*win(side(before, False)))}', '',
             '| # | 시각 | 결과 | 선/후 | 우리 픽 | 상대 픽 | 우리 밴 | 밴당함 | 리더 |', '|---|---|---|---|---|---|---|---|---|']
    for i, m in enumerate(today, 1):
        opp = list(dict.fromkeys((m.get('opp_ids') or {}).values()))
        lines.append('| {} | {} | {} | {} | {} | {} | {} | {} | {} |'.format(
            i, str(m.get('ended') or '')[11:16], {'victory': '승', 'defeat': '패', 'draw': '무'}.get(m['result'], m['result']),
            {True: '선', False: '후'}.get(m.get('first_pick'), '?'),
            ', '.join(name(x) for x in m['own']), ', '.join(name(x) for x in opp),
            name(m.get('our_ban_id')), name(m.get('banned_ours')), name(m.get('leader'))))
    lost = collections.Counter(x for m in today if m['result'] == 'defeat'
                               for x in set((m.get('opp_ids') or {}).values()))
    if lost:
        lines += ['', '- 진 경기에 자주 나온 상대: ' + ', '.join(f'{name(x)} {n}' for x, n in lost.most_common(8))]
    out = os.path.join(ROOT, 'docs', 'okjeol', day + '.md')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    return out, win(today), win(before)


if __name__ == '__main__':
    low_priority()
    args = sys.argv[1:]
    print(*main(args[0] if args else None, args[1] if len(args) > 1 else 'account2'))
