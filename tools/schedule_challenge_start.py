"""Queue 'challenge:start' for every account at a scheduled time (Windows Task Scheduler).

2026-11-21 user request: start the World Arena Challenge on all 3 accounts at 04:00.
Same path as the dashboard 'All: continuous start' button: one queued command per
account in data-runtime/remote.sqlite3, picked up by RemoteCommands.run() of the running
manager (worker.start_remote). An account that already has a queued/running challenge
start is left alone. The result is appended to data-runtime/scheduled-challenge.log.

2026-11-21 06:45 user request: SWC on all accounts at 07:30 ('swc:start'). A running
challenge finishes its current match and switches (ChallengeTask.request defers), so
an SWC start waits up to 15 minutes for the result; its log is scheduled-swc.log.
"""
import secrets
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / 'data-runtime/remote.sqlite3'
LOG = ROOT / 'data-runtime/scheduled-challenge.log'
ACCOUNTS = ('account1', 'account2', 'account3')


def log(text):
    global LOG
    line = time.strftime('%Y-%m-%d %H:%M:%S ') + text
    with LOG.open('a', encoding='utf-8') as f:
        f.write(line + '\n')
    print(line)


def main(action='challenge:start'):
    global LOG
    if action.startswith('swc:'):LOG = ROOT / 'data-runtime/scheduled-swc.log'
    db = sqlite3.connect(DB, isolation_level=None, timeout=30)
    db.execute('PRAGMA busy_timeout=30000')
    ids = {}
    for account in ACCOUNTS:
        busy = db.execute("SELECT id FROM commands WHERE account=? AND action=? AND status IN ('queued','running')",
                          (account, action)).fetchone()
        if busy:
            log(f'{account} {action}: 기존 요청 유지 ({busy[0]})')
            continue
        cid = secrets.token_hex(6)
        db.execute('INSERT INTO commands VALUES(?,?,?,?,?,?,?)',
                   (cid, 'local-schedule', account, action, time.time() + 300, 'queued', ''))
        ids[account] = cid
        log(f'{account} {action}: 예약 요청 접수 ({cid})')
    wait = 900 if action.startswith('swc:') else 120
    deadline = time.time() + wait
    while ids and time.time() < deadline:
        time.sleep(2)
        for account, cid in list(ids.items()):
            status, detail = db.execute('SELECT status,detail FROM commands WHERE id=?', (cid,)).fetchone()
            if status not in ('queued', 'running'):
                log(f'{account} {action}: {status} · {detail}')
                ids.pop(account)
    for account, cid in ids.items():
        status, = db.execute('SELECT status FROM commands WHERE id=?', (cid,)).fetchone()
        log(f'{account} {action}: {wait // 60}분 내 결과 없음 (현재 {status}) - 관리자 실행 여부 확인 필요')


if __name__ == '__main__':
    main(*sys.argv[1:2])
