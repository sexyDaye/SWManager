"""Background audit loop (design 31): every 15 s read new runtime.log lines -> recognition events (all accounts);
every finished World Arena match -> 옥절 match audit + aggregate summary, frame anomalies (all accounts).
Single instance (logs/watch.lock with pid). Never sends input to the game; a failure only skips one round.
Start: wa_audit/start_watch.bat (also started by run-manager.bat).
"""
import json
import logging
import os
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wa_audit.common import OUT, MATCHLOG, LOG, read_log, load_jsonl, write_json, day   # noqa: E402
from wa_audit import okjeol, recog, analyze                                             # noqa: E402

STATE = OUT / 'state.json'
LOCK = OUT / 'watch.lock'
PERIOD = 15.0


def alive(pid):
    try:
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259
    except Exception:
        return False


def take_lock():
    OUT.mkdir(parents=True, exist_ok=True)
    if LOCK.exists():
        try:
            pid = int(LOCK.read_text().strip() or 0)
        except ValueError:
            pid = 0
        if pid and pid != os.getpid() and alive(pid):
            return False
    LOCK.write_text(str(os.getpid()))
    return True


def load_state():
    try:
        return json.loads(STATE.read_text(encoding='utf8'))
    except Exception:
        return {}


def finished(path):
    rows = load_jsonl(path)
    return bool(rows) and any(r.get('result') for r in rows[-3:]), rows


def round_once(state, rc):
    size = LOG.stat().st_size if LOG.exists() else 0
    offset = state.get('offset')
    if offset is None or offset > size:
        offset = None                                  # first run or log replaced: start from now
        since = time.time() - 60
    else:
        since = None
    entries = []
    last = offset if offset is not None else None
    for entry in read_log(since=since, offset=offset):
        entries.append(entry)
        last = entry[0]
    if entries:
        rc.feed(entries)
    state['offset'] = last if last is not None else size
    done = set(state.get('matches', []))
    changed = False
    for path in sorted(MATCHLOG.glob('*.jsonl'), key=lambda p: p.stat().st_mtime)[-40:]:
        if path.stem in done or time.time() - path.stat().st_mtime > 6 * 3600:
            continue
        ok, rows = finished(path)
        if not ok:
            continue
        done.add(path.stem)
        acc = next((r.get('account') for r in rows if r.get('account')), None)
        recog.match_anomalies(path.stem)
        # 2026-11-30 17:25: full records for all three accounts (다에·희옥 in logs/<account>, not in 옥절's analysis)
        rec = okjeol.build(path.stem, accounts=('account1', 'account2', 'account3'))
        if rec:
            okjeol.write(rec)
            changed = changed or acc == okjeol.OKJEOL
    state['matches'] = sorted(done)[-500:]
    if changed or time.time() - state.get('rating_at', 0) > 600:
        # Design 33 M3: 승점/순위 from each match's lobby frame (all accounts) -> data-runtime/wa-rating.sqlite3
        try:
            from wa_audit import rating
            rating.update(limit=20)
        except Exception:
            logging.error('rating read failed\n%s', traceback.format_exc())
        state['rating_at'] = time.time()
    if changed:
        analyze.report(since=state.get('since'), do_apply=bool(state.get('auto_apply')))
    if entries or changed or time.time() - state.get('summary_at', 0) > 300:
        recog.summary(day(time.time()))
        state['summary_at'] = time.time()
    write_json(STATE, state)


def main():
    logging.basicConfig(filename=str(OUT / 'watch.log'), level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    if not take_lock():
        print('wa_audit watch already running')
        return
    rc = recog.Recog(shots=True)
    state = load_state()
    state.setdefault('since', time.strftime('%Y-%m-%d'))
    # matches finished before this start are not re-audited by the loop (backfill: python -m wa_audit.okjeol --since)
    if not state.get('matches'):
        state['matches'] = [p.stem for p in MATCHLOG.glob('*.jsonl') if time.time() - p.stat().st_mtime > 600]
    logging.info('watch started pid %s', os.getpid())
    while True:
        try:
            round_once(state, rc)
        except Exception:
            logging.error('round failed\n%s', traceback.format_exc())
        time.sleep(PERIOD)


if __name__ == '__main__':
    main()
