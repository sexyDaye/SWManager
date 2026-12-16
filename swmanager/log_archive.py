"""Daily log files and a one-page daily summary (2026-12-09, v1.1.0, design 38).

User 2026-12-09 (plan 2 of "1234 순서대로"): runtime.log had grown to 127 MB, so every investigation re-read a huge
file (tokens, timeouts). Now:

* At manager start (after the process lock, before logging opens the file) lines of earlier days move from
  data-runtime/runtime.log to data-runtime/logs/runtime-YYYY-MM-DD.log; today's lines stay in runtime.log, so tools
  that read its tail keep working. Archives older than KEEP_DAYS are deleted.
* data-runtime/daily/daily-YYYY-MM-DD.md: pauses per account and reason with times, stall recoveries, manager
  starts, World Arena results per account, top errors and warnings. Written for each archived day and refreshed
  for today every hour by the manager ('daily-summary' thread). `python -m swmanager.log_archive [YYYY-MM-DD]`.
Start here before reading raw logs.
"""
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

LOG = logging.getLogger('swmanager')
KST = ZoneInfo('Asia/Seoul')
KEEP_DAYS = 45
DATE = re.compile(r'^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})')
PAUSE = re.compile(r' (account\d) paused: (.+)$')
NUM = re.compile(r'\d+')
HEX = re.compile(r'\b[0-9a-f]{8,}\b')


def today_kst():
    return datetime.now(KST).strftime('%Y-%m-%d')


def archive(data_dir, today=None):
    """Move earlier days' lines out of runtime.log. Returns the archived dates (may be empty)."""
    data = Path(data_dir)
    log = data / 'runtime.log'
    today = today or today_kst()
    if not log.exists():
        return []
    with open(log, 'rb') as fh:
        first = fh.readline().decode('utf-8', 'replace')
    m = DATE.match(first)
    if m and m.group(1) >= today:
        return []
    folder = data / 'logs'
    folder.mkdir(exist_ok=True)
    keep = data / 'runtime.log.today'
    outs, dates, current = {}, [], None
    try:
        with open(log, 'rb') as src, open(keep, 'wb') as rest:
            for line in src:
                m = DATE.match(line[:20].decode('ascii', 'replace'))
                if m:
                    current = m.group(1)
                if current is None or current >= today:
                    rest.write(line)
                    continue
                out = outs.get(current)
                if out is None:
                    out = outs[current] = open(folder / f'runtime-{current}.log', 'ab')
                    dates.append(current)
                out.write(line)
    finally:
        for out in outs.values():
            out.close()
    try:
        os.replace(keep, log)
    except OSError:
        # Another process has runtime.log open: leave it whole, drop the copies of this pass.
        LOG.warning('runtime.log could not be replaced; archive skipped this start')
        keep.unlink(missing_ok=True)
        for d in dates:
            (folder / f'runtime-{d}.log').unlink(missing_ok=True)
        return []
    cutoff = (datetime.strptime(today, '%Y-%m-%d') - timedelta(days=KEEP_DAYS)).strftime('%Y-%m-%d')
    for old in folder.glob('runtime-*.log'):
        if old.stem.removeprefix('runtime-') < cutoff:
            old.unlink(missing_ok=True)
    return dates


def normalise(text):
    return NUM.sub('N', HEX.sub('<id>', text))[:150]


def world_arena(data, day):
    rows = defaultdict(Counter)
    paths = [('', data / 'world-arena.sqlite3')] + [(p.name.removeprefix('identity-'), p / 'world-arena.sqlite3')
                                                    for p in sorted(data.glob('identity-*'))]
    for tag, path in paths:
        if not path.exists():
            continue
        try:
            db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
            try:
                for account, result, n in db.execute(
                        'SELECT account,result,count(*) FROM rta_matches WHERE day=? GROUP BY account,result', (day,)):
                    rows[account + (' #' + tag if tag else '')][result] += n
            finally:
                db.close()
        except sqlite3.Error:
            continue
    return rows


def okjeol_kpi(data, day):
    """2026-12-16 design 33 daily cycle: 옥절 World Arena KPI section (tools/claude/okjeol_daily.py), only for a finished
    day of the real data-runtime (once per archived day, never in the hourly refresh of today, never for test dirs).
    Also appends that day's line to data-runtime/okjeol-kpi-daily.jsonl. Any failure leaves the summary as it was."""
    root = Path(__file__).resolve().parent.parent
    if day >= today_kst() or Path(data).resolve() != (root / 'data-runtime').resolve():
        return []
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('okjeol_daily', root / 'tools' / 'claude' / 'okjeol_daily.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.section(day)
    except Exception:
        LOG.exception('okjeol daily KPI for %s failed', day)
        return []


def summarize(data_dir, day, source=None):
    data = Path(data_dir)
    source = Path(source) if source else (data / 'runtime.log' if day == today_kst() else data / 'logs' / f'runtime-{day}.log')
    pauses, pause_count, errors, warnings, recover, starts = [], Counter(), Counter(), Counter(), [], 0
    tracebacks = 0
    if source.exists():
        with open(source, 'rb') as fh:
            for raw in fh:
                line = raw.decode('utf-8', 'replace').rstrip('\r\n')
                if line.startswith('Traceback'):
                    tracebacks += 1
                m = DATE.match(line)
                if not m or m.group(1) != day:
                    continue
                clock, body = m.group(2), line[24:]
                p = PAUSE.search(line)
                if p:
                    pauses.append((clock, p.group(1), p.group(2)))
                    pause_count[(p.group(1), p.group(2))] += 1
                if 'stall recovery' in body:
                    recover.append(clock + ' ' + body.split(' ', 1)[-1][:160])
                if 'banner watch started' in body and 'account1' in body:
                    starts += 1
                if body.startswith('ERROR') or body.startswith('CRITICAL'):
                    errors[normalise(body)] += 1
                elif body.startswith('WARNING') and not p:
                    warnings[normalise(body)] += 1
    out = [f'# 일일 요약 {day}', '',
           f'원본: `{source.relative_to(data) if source.is_relative_to(data) else source}` · 생성 {datetime.now(KST):%m-%d %H:%M}', '',
           f'- 관리자 시작 {starts}번 · 정지 {len(pauses)}건 · 자동 복구 {len(recover)}건 · 오류 {sum(errors.values())}줄 · Traceback {tracebacks}개', '']
    wa = world_arena(data, day)
    if wa:
        out += ['## 월드아레나', '']
        for account in sorted(wa):
            c = wa[account]
            out.append(f'- {account}: {sum(c.values())}판 {c["victory"]}승 {c["defeat"]}패' + (f' {c["draw"]}무' if c['draw'] else ''))
        out.append('')
    out += okjeol_kpi(data, day)
    out += ['## 정지 (계정·사유별)', '']
    if pause_count:
        for (account, reason), n in sorted(pause_count.items(), key=lambda x: (x[0][0], -x[1])):
            times = ', '.join(t for t, a, r in pauses if a == account and r == reason)[:120]
            out.append(f'- {account} `{reason}` ×{n} — {times}')
    else:
        out.append('- 없음')
    out += ['', '## 자동 복구', ''] + ([f'- {r}' for r in recover[-20:]] or ['- 없음'])
    out += ['', '## 오류 상위', ''] + ([f'- ×{n} {t}' for t, n in errors.most_common(10)] or ['- 없음'])
    out += ['', '## 경고 상위', ''] + [f'- ×{n} {t}' for t, n in warnings.most_common(12)]
    reports = data / 'daily'
    reports.mkdir(exist_ok=True)
    path = reports / f'daily-{day}.md'
    path.write_text('\n'.join(out) + '\n', encoding='utf-8')
    return path


def start(manager, archived=()):
    data = manager.cfg['data_dir']

    def loop():
        for day in archived:
            try:
                summarize(data, day)
            except Exception:
                LOG.exception('daily summary for %s failed', day)
        while True:
            try:
                summarize(data, today_kst())
            except Exception:
                LOG.exception('daily summary failed')
            time.sleep(3600)
    threading.Thread(target=loop, daemon=True, name='daily-summary').start()


if __name__ == '__main__':
    root = Path(__file__).resolve().parent.parent / 'data-runtime'
    print(summarize(root, sys.argv[1] if len(sys.argv) > 1 else today_kst()))
