"""Per-thread CPU report (2026-12-09, v1.1.0, design 39).

User 2026-12-09 "프로그램이 무거워지기도했고" (plan 4): the manager process used ~21 % of a 16-core PC (about 3.4 cores)
and 2.3 GB - more than the three emulators together. Before cutting anything, measure which threads spend it.
Every INTERVAL seconds the CPU time of every Python thread (Windows GetThreadTimes on threading.native_id) is
compared with the previous pass; data-runtime/reports/cpu-latest.txt gets the top threads (percent of one core)
and one log line 'cpu top:' is written. Diagnostics only: nothing is throttled here.
"""
import ctypes
import logging
import threading
import time
from ctypes import wintypes
from pathlib import Path

LOG = logging.getLogger('swmanager')
INTERVAL = 600
THREAD_QUERY_LIMITED_INFORMATION = 0x0800


def thread_seconds(native_id):
    """User+kernel CPU seconds of one OS thread, or None."""
    k32 = ctypes.windll.kernel32
    handle = k32.OpenThread(THREAD_QUERY_LIMITED_INFORMATION, False, native_id)
    if not handle:
        return None
    try:
        c, e, kt, ut = (wintypes.FILETIME() for _ in range(4))
        if not k32.GetThreadTimes(handle, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut)):
            return None
        total = 0
        for ft in (kt, ut):
            total += (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        return total / 1e7
    finally:
        k32.CloseHandle(handle)


def snapshot():
    out = {}
    for t in threading.enumerate():
        nid = getattr(t, 'native_id', None)
        if nid:
            sec = thread_seconds(nid)
            if sec is not None:
                out[nid] = (t.name, sec)
    return out


def report(before, after, span):
    rows = []
    for nid, (name, sec) in after.items():
        prev = before.get(nid, (name, sec if nid not in before else 0))[1]
        rows.append((max(0.0, sec - prev) / span * 100, name))
    rows.sort(reverse=True)
    return rows


def start(manager):
    path = Path(manager.cfg['data_dir']) / 'reports'

    def loop():
        before, t0 = snapshot(), time.monotonic()
        while True:
            time.sleep(INTERVAL)
            try:
                after, t1 = snapshot(), time.monotonic()
                rows = report(before, after, t1 - t0)
                before, t0 = after, t1
                total = sum(p for p, _ in rows)
                path.mkdir(exist_ok=True)
                lines = [time.strftime('%Y-%m-%d %H:%M:%S') + ' python threads total %.0f%% of one core (last %d s)' % (total, INTERVAL)]
                lines += ['%6.1f%%  %s' % (p, n) for p, n in rows[:20]]
                (path / 'cpu-latest.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
                LOG.info('cpu top: total %.0f%% · %s', total, ' · '.join('%s %.0f%%' % (n, p) for p, n in rows[:6]))
            except Exception:
                LOG.exception('cpu report failed')
    threading.Thread(target=loop, daemon=True, name='cpu-report').start()
