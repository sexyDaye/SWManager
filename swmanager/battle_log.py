"""Per-account battle and resource log (user 2026-11-13).

Records every Arena and Dimension Arena battle with its result (one wing each)
and the yellow energy actually spent/bought per day. Shown in the manager
(명예훈장 현황 → 전투 기록), the Excel workbook and KakaoTalk ('전투 기록').
"""
import sqlite3
import threading
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

KINDS = {'arena': '아레나', 'dimension_arena': '차원 아레나'}
NAMES = {'account1': '1번', 'account2': '2번', 'account3': '3번'}
MAX_STEP = 150          # a larger drop between two readings is a misread
_LOCK = threading.Lock()


def today():
    return datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y-%m-%d')


class BattleLog:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / 'battle-log.sqlite3'
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS battles (at REAL, account TEXT, day TEXT, kind TEXT, result TEXT, cost INTEGER)')
            db.execute('CREATE TABLE IF NOT EXISTS energy (account TEXT, day TEXT, used INTEGER, purchased INTEGER, '
                       'PRIMARY KEY(account, day))')
            # 2026-11-13 user: red (dimension) energy spent per day as well.
            # 2026-11-13 user: Arena medals (rivals / matches) apart from World Arena.
            db.execute('CREATE TABLE IF NOT EXISTS arena_medals (at REAL, account TEXT, day TEXT, medals INTEGER)')
            if 'red_used' not in [r[1] for r in db.execute('PRAGMA table_info(energy)')]:
                db.execute('ALTER TABLE energy ADD COLUMN red_used INTEGER NOT NULL DEFAULT 0')

    def db(self):
        return sqlite3.connect(self.path, timeout=15)

    def battle(self, account, kind, result, cost=1):
        with _LOCK, self.db() as db:
            db.execute('INSERT INTO battles VALUES (?,?,?,?,?,?)', (time.time(), account, today(), kind, result, cost))

    def energy(self, account, used=0, purchased=0, red_used=0):
        if not used and not purchased and not red_used:
            return
        with _LOCK, self.db() as db:
            db.execute('INSERT INTO energy (account, day, used, purchased, red_used) VALUES (?,?,?,?,?) '
                       'ON CONFLICT(account, day) DO UPDATE SET used=used+excluded.used, '
                       'purchased=purchased+excluded.purchased, red_used=red_used+excluded.red_used',
                       (account, today(), int(used), int(purchased), int(red_used)))

    def arena_medal(self, account, medals):
        with _LOCK, self.db() as db:
            db.execute('INSERT INTO arena_medals VALUES (?,?,?,?)', (time.time(), account, today(), int(medals)))

    def arena_medal_gains(self):
        """{account: {'balance': n, 'days': {day: gain}}} from lobby readings.

        A gain is an increase of 1..100 between consecutive readings less than
        3 h apart; decreases (shop) and larger jumps (misreads) are ignored."""
        out = defaultdict(lambda: {'balance': None, 'days': defaultdict(int)})
        with self.db() as db:
            rows = db.execute('SELECT account, at, day, medals FROM arena_medals ORDER BY account, at').fetchall()
        last = {}
        for account, at, day, medals in rows:
            prev = last.get(account)
            if prev and at - prev[0] < 3 * 3600 and 0 < medals - prev[1] <= 100:
                out[account]['days'][day] += medals - prev[1]
            if not prev or abs(medals - prev[1]) <= 2000:
                last[account] = (at, medals); out[account]['balance'] = medals
        return out

    def report(self):
        """{period: {account: {kind: [wins, losses, draws], 'energy_used': n, 'energy_bought': n}}}"""
        out = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
        with self.db() as db:
            for account, day, kind, result, n in db.execute(
                    'SELECT account, day, kind, result, count(*) FROM battles GROUP BY account, day, kind, result'):
                for key in (day, day[:7], day[:4], 'total'):
                    out[key][account][f'{kind}:{result}'] += n
            for account, info in self.arena_medal_gains().items():
                for day, gain in info['days'].items():
                    for key in (day, day[:7], day[:4], 'total'):
                        out[key][account]['arena_medals'] += gain
            for account, day, used, bought, red in db.execute('SELECT account, day, used, purchased, red_used FROM energy'):
                for key in (day, day[:7], day[:4], 'total'):
                    out[key][account]['energy_used'] += used; out[key][account]['energy_bought'] += bought
                    out[key][account]['red_used'] += red
        return out

    @staticmethod
    def record_text(cell, kind):
        w, l, d = cell.get(f'{kind}:victory', 0), cell.get(f'{kind}:defeat', 0), cell.get(f'{kind}:draw', 0)
        n = w + l + d
        return f'{w}승{l}패' + (f'{d}무' if d else '') + (f' {round(100 * w / n)}%' if n else '') if n else '-'

    def text(self, days=7):
        r = self.report()
        keys = sorted((k for k in r if len(k) == 10), reverse=True)[:days]
        lines = ['전투·자원 (최근 %d일)' % days]
        for day in keys:
            lines += ['', day[5:].replace('-', '.')]
            for account in sorted(r[day]):
                c = r[day][account]
                lines.append(f" {NAMES.get(account, account)} 아레나 {self.record_text(c, 'arena')} · "
                             f"차원 {self.record_text(c, 'dimension_arena')}")
                lines.append(f"    번개 {c.get('energy_used', 0):,}" + (f"(+구매 {c['energy_bought']:,})" if c.get('energy_bought') else '')
                             + f" · 붉은 번개 {c.get('red_used', 0):,}")
        return '\n'.join(lines) if keys else '아직 기록이 없습니다. (11-13부터 기록)'

    def rows(self, length=10):
        r = self.report()
        out = []
        for period in sorted((k for k in r if k != 'total' and len(k) == length), reverse=True):
            for account in sorted(r[period]):
                c = r[period][account]
                row = [period, NAMES.get(account, account) + ' 계정']
                for kind in KINDS:
                    w, l, d = (c.get(f'{kind}:{x}', 0) for x in ('victory', 'defeat', 'draw'))
                    row += [w + l + d, w, l, round(100 * w / (w + l + d), 1) if w + l + d else None]
                row += [c.get('energy_used', 0), c.get('energy_bought', 0), c.get('red_used', 0)]
                out.append(row)
        return out

    HEADER = ['기간', '계정', '아레나 경기', '아레나 승', '아레나 패', '아레나 승률(%)',
              '차원 경기', '차원 승', '차원 패', '차원 승률(%)', '번개 사용', '번개 구매', '붉은 번개 사용']


def shared(data_dir):
    global _SHARED
    try:
        return _SHARED
    except NameError:
        _SHARED = BattleLog(data_dir)
        return _SHARED
