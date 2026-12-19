"""Daily automatic World Arena start for accounts that opt in (2026-12-06, 옥절 심판자3).

User 2026-12-06: "옥절계정 심판자3단계까지 가게끔 너가 알아서해줘" / "2주후에 시즌종료 … 너가 주체적으로 점수올리기위한 판단을해".
The score is a ±10 random walk at our ~50% win rate, so every unused wing is a lost chance to touch the target
(12-05 played 14 of 30). docs/okjeol/punisher3-goal-20261206.md.

Per account in manager-config.json: "world_arena_daily_auto_from": "HH:MM" (Korea time). Once per Korea day, after
that time, the same admission as the dashboard button / KakaoTalk / queue_command (`world_arena_controls.start_worker`)
is used - but only for a worker that is running normally: never for a paused, manually stopped or emergency-stopped
account (start_worker would resume it), never while a World Arena request is already active, and never after the
account's `world_arena_stop_at_points` target was reached. One successful start per day: a run the user stops later
that day is not restarted. The day marker lives in data-runtime/wa-daily-auto.json.
"""
import json
import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

LOG = logging.getLogger(__name__)
KST = ZoneInfo('Asia/Seoul')
RETRY_SECONDS = 600


def marker_path(manager):
    return Path(manager.cfg['data_dir']) / 'wa-daily-auto.json'


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def due(account, now):
    raw = account.get('world_arena_daily_auto_from')
    try:
        hh, mm = (int(x) for x in str(raw).split(':'))
    except (TypeError, ValueError):
        return False
    local = now.astimezone(KST)
    return (local.hour, local.minute) >= (hh, mm)


def eligible(manager, worker):
    """None when a start may be tried now, else the reason it is skipped."""
    cycle = getattr(worker, 'world_cycle', None)
    if cycle is None:
        return 'no world arena profile'
    if getattr(manager, 'emergency', None) is not None and manager.emergency.is_set():
        return 'emergency stop'
    for flag in ('paused', 'stop'):
        event = getattr(worker, flag, None)
        if event is not None and event.is_set():
            return flag
    store = getattr(worker, 'store', None)
    if store is not None and store.flag(worker.id, 'manual_pause'):
        return 'manual pause'
    if cycle.active or cycle.task.get('start_requested'):
        return 'world arena already running'
    if getattr(cycle, 'points_target_reached', lambda: False)():
        return 'target points reached'
    return None


def marker_key(worker):
    """Design 40 (2026-12-09): one day marker per game account of a slot (희옥 'account3', 훈익 'account3#hunik')."""
    account = getattr(worker, 'account', None) or {}
    key = account.get('identity')
    return worker.id + '#' + key if key else worker.id


ENTRY_RETRY_SECONDS = 120
ENTRY_RETRY_MAX = 3


def entry_failed(cycle, mark):
    """True when today's accepted start never reached a running batch and the request is gone (2026-12-19).

    09:30 옥절: start_worker accepted, but the lobby entry halted 90 s later (world_arena_entry_screen_required, a
    finished dungeon in the village); the marker already said done, so after the 09:44 relogin no start came and
    옥절 played 0 World Arena matches until the user asked at 11:2x. A start that did run (the batch became active
    at any pass) stays done, so a run the user stops later that day is still not restarted.
    """
    task = getattr(cycle, 'task', None) or {}
    if mark.get('confirmed') or cycle.active or task.get('start_requested'):
        return False
    if time.time() - mark.get('at', 0) < ENTRY_RETRY_SECONDS:
        return False
    return task.get('phase') in ('halted', 'stopped', 'starting') and mark.get('entry_retries', 0) < ENTRY_RETRY_MAX


def tick(manager, now=None, path=None):
    """Try today's start for each opted-in account; returns {account: outcome} for this pass."""
    from .world_arena_controls import start_worker
    now = now or datetime.now(KST)
    today = now.astimezone(KST).strftime('%Y-%m-%d')
    path = path or marker_path(manager)
    marks = load(path)
    out = {}
    for worker in manager.workers:
        account = getattr(worker, 'account', None) or {}
        if not due(account, now):
            continue
        mark = marks.get(marker_key(worker)) or {}
        retries = 0
        if mark.get('day') == today and mark.get('done'):
            cycle = getattr(worker, 'world_cycle', None)
            if cycle is None:
                continue
            if not mark.get('confirmed') and 'at' in mark and cycle.active:
                mark['confirmed'] = True       # the batch is running: today's start really happened
                marks[marker_key(worker)] = mark
                _save(path, marks)
                continue
            if 'at' not in mark or not entry_failed(cycle, mark):
                continue
            error = str((getattr(cycle, 'task', None) or {}).get('start_error') or '')
            if '날개' in error:
                mark['confirmed'] = True       # no wings left: nothing to retry today
                marks[marker_key(worker)] = mark
                _save(path, marks)
                continue
            retries = mark.get('entry_retries', 0) + 1
        elif mark.get('day') == today and time.time() - mark.get('tried', 0) < RETRY_SECONDS:
            continue
        reason = eligible(manager, worker)
        if reason:
            out[worker.id] = 'skipped: ' + reason
            continue
        try:
            state, message = start_worker(manager, worker)
            marks[marker_key(worker)] = {'day': today, 'done': True, 'at': time.time(), 'message': message,
                                         **({'entry_retries': retries} if retries else {})}
            out[worker.id] = 'started: ' + str(message)
            if retries:
                LOG.info('%s world arena daily auto start: entry failed before the lobby, retry %d/%d: %s',
                         worker.id, retries, ENTRY_RETRY_MAX, message)
            else:
                LOG.info('%s world arena daily auto start: %s', worker.id, message)
        except ValueError as exc:
            # Used-up wings end today's attempts; anything else (trade to confirm, entry not ready) retries later.
            done = '날개를 모두 사용' in str(exc) or '목표 승점' in str(exc)
            marks[marker_key(worker)] = {'day': today, 'done': done, 'tried': time.time(), 'message': str(exc)}
            out[worker.id] = 'refused: ' + str(exc)
            LOG.info('%s world arena daily auto start refused: %s', worker.id, exc)
        except Exception:
            marks[marker_key(worker)] = {'day': today, 'done': False, 'tried': time.time(), 'message': 'error'}
            out[worker.id] = 'error'
            LOG.exception('%s world arena daily auto start failed', worker.id)
        _save(path, marks)
    return out


def _save(path, marks):
    try:
        Path(path).write_text(json.dumps(marks, ensure_ascii=False, indent=2), encoding='utf-8')
    except OSError:
        LOG.warning('world arena daily auto marker could not be saved')


def loop(manager, interval=60):
    time.sleep(180)  # let workers reach a recognised screen after a (re)start
    while True:
        try:
            tick(manager)
        except Exception:
            LOG.exception('world arena daily auto pass failed')
        time.sleep(interval)


def start(manager):
    if not any((getattr(w, 'account', None) or {}).get('world_arena_daily_auto_from') for w in manager.workers):
        return
    threading.Thread(target=loop, args=(manager,), daemon=True, name='wa-daily-auto').start()
