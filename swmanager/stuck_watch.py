"""Stuck watch and diagnosis snapshot (design 42, 2026-12-10).

User 2026-12-10 15:2x: "이런문제가 자꾸 발생하는 원인이 뭐야? 재발 방지 하고싶은데 자꾸 같은데다가 토큰을 쓰니까".
Bot-side 'waiting' could last forever without anybody being told (3번 훈익->희옥 held 1 h on an automatic dungeon
entry re-armed every 30 s; a startup-helper TypeError repeated 135 times). Every 30 s this thread

A. writes data-runtime/diagnose.json: per account what it is doing, what holds it and for how long
   (read by tools/claude/why_stuck.py -- look there before searching the logs);
B. alerts once per episode (Kakao progress report '[서머너즈워 막힘 감시]' + log 'stuck watch:'):
   1. a due identity switch held by the same reason > 30 min (user request: 10 min), except bounded jobs;
   2. a bot-side stop (stall-recovery reasons, identity switch) still on after 15 min;
   3. the automatic first-dungeon entry re-armed for 10 min (cannot find the portal): it rests 30 min;
   4. the same background error (thread + place) 3 times in 10 min.
Nothing here taps the game.
"""
import json
import logging
import threading
import time
import traceback
from pathlib import Path

LOG = logging.getLogger('swmanager')
FILE = 'diagnose.json'
CHECK_SECONDS = 30
HOLD_LIMIT = 30 * 60
USER_HOLD_LIMIT = 10 * 60
PAUSE_LIMIT = 15 * 60
INITIAL_LIMIT = 10 * 60
INITIAL_GAP = 3 * 60          # the entry ticket comes and goes every 30 s; a 3 min absence ends the episode
INITIAL_REST = 30 * 60
ERROR_WINDOW = 10 * 60
ERROR_COUNT = 3
REPEAT_ALERT = 3600
BOUNDED_HOLDS = ('world arena batch', 'trial tower', 'red energy (dimension) batch')


# ------------------------------------------------------------------------------------------------ errors
class ErrorCounter(logging.Handler):
    """Counts logged exceptions by (thread, error type, innermost place)."""

    def __init__(self):
        super().__init__(level=logging.ERROR)
        self.seen_lock = threading.Lock()   # not self.lock: logging.Handler.handle() already holds that one
        self.seen = {}

    def emit(self, record):
        if not record.exc_info or not record.exc_info[1]:
            return
        try:
            exc = record.exc_info[1]
            frames = traceback.extract_tb(record.exc_info[2])
            place = '%s:%d' % (Path(frames[-1].filename).name, frames[-1].lineno) if frames else '?'
            key = '%s %s at %s' % (record.threadName, type(exc).__name__, place)
            with self.seen_lock:
                stamps = [t for t in self.seen.get(key, ()) if record.created - t < ERROR_WINDOW]
                stamps.append(record.created)
                self.seen[key] = stamps
        except Exception:
            pass

    def repeated(self, now):
        with self.seen_lock:
            return {k: len(v) for k, v in self.seen.items()
                    if len([t for t in v if now - t < ERROR_WINDOW]) >= ERROR_COUNT}


# ------------------------------------------------------------------------------------------------ snapshot
def _get(obj, *names, default=None):
    for name in names:
        obj = getattr(obj, name, None) if not isinstance(obj, dict) else obj.get(name)
        if obj is None:
            return default
    return obj


def rotation_rows(data_dir):
    try:
        return json.loads((Path(data_dir) / 'identity-rotation.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def account_view(manager, w, rows, now):
    from . import morning_routine
    paused = bool(getattr(w, 'paused', None) and w.paused.is_set())
    world = getattr(w, 'world_cycle', None)
    wt = (getattr(world, 'task', None) or {}) if world else {}
    ticket = getattr(w, 'remote_ticket', None) or {}
    history = list(getattr(w, 'history', None) or [])
    last_input = next((t for t, a in reversed(history) if not str(a).startswith('정지')), None)
    seen = getattr(w, 'last_image_seen', None)
    try:
        routine = morning_routine.task(w)
    except Exception:
        routine = {}
    try:
        unresolved = len(w.store.unresolved(w.id) or [])
    except Exception:
        unresolved = 0
    view = {
        'name': (getattr(w, 'account', None) or {}).get('summoner_name') or getattr(w, 'name', w.id),
        'identity': (getattr(w, 'account', None) or {}).get('identity') or 'default',
        'state': getattr(w, 'state', None), 'streak': getattr(w, 'streak', None),
        'paused': paused, 'reason': getattr(w, 'reason', None) if paused else None,
        'manual_pause': bool(_safe_flag(w, 'manual_pause')),
        'operation': bool(getattr(w, 'operation', None)), 'unresolved': unresolved,
        'remote': ticket.get('action'), 'remote_initial': bool(ticket.get('initial')),
        'expected': sorted(getattr(w, 'expected', None) or []),
        'activity': _get(w, 'activity', 'task', 'goal') if _get(w, 'activity', 'active') else None,
        'world_arena': ({'active': bool(getattr(world, 'active', False)), 'phase': wt.get('phase'),
                         'no_more': bool(wt.get('no_more_matches'))} if world else None),
        'arena': _get(w, 'arena_cycle', 'phase') or None,
        'dimension': bool(_get(w, 'dimension_cycle', 'active')),
        'world_boss': bool(_get(w, 'world_boss', 'active')),
        'tower': bool(_get(w, 'tower_cycle', 'active')),
        'routine': routine.get('phase') if routine.get('phase') not in (None, 'done') else None,
        'last_input_min': round((now - last_input) / 60, 1) if last_input else None,
        'last_frame_s': round(now - seen, 1) if isinstance(seen, (int, float)) and seen > 1e9 else None,
    }
    row = rows.get(w.id)
    if row:
        held = row.get('held') or {}
        view['rotation'] = {'current': row.get('current'), 'since_min': round((now - row.get('since', now)) / 60),
                            'user_request': row.get('user_request'),
                            'held': held.get('why'), 'held_min': round((now - held['since']) / 60) if held else None}
    return view


def _safe_flag(w, name):
    try:
        return w.store.flag(w.id, name)
    except Exception:
        return None


# ------------------------------------------------------------------------------------------------ watch
class StuckWatch:
    def __init__(self, manager):
        self.manager = manager
        self.data_dir = Path(manager.cfg['data_dir'])
        self.errors = ErrorCounter()
        self.pause_since = {}
        self.initial = {}          # account -> [first seen, last seen]
        self.alerted = {}          # alert key -> time
        self.alerts = []

    def install(self):
        logging.getLogger().addHandler(self.errors)

    def alert(self, key, text, now):
        if now - self.alerted.get(key, 0) < REPEAT_ALERT:
            return False
        self.alerted[key] = now
        LOG.warning('stuck watch: %s', text)
        self.alerts = (self.alerts + [{'at': now, 'text': text}])[-20:]
        try:
            data = {'kind': 'progress_report', 'text': '[서머너즈워 막힘 감시]\n' + text}
            eid = self.manager.store.event('stuck_watch', data)
            self.manager.notifier.submit(eid, 'stuck_watch', data)
        except Exception:
            LOG.exception('stuck watch notification failed')
        return True

    def tick(self, now=None):
        from .stall_recovery import SCREEN_PAUSES
        now = time.time() if now is None else now
        rows = rotation_rows(self.data_dir)
        out = {'at': now, 'time': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now)), 'accounts': {}}
        for w in list(getattr(self.manager, 'workers', [])):
            try:
                view = account_view(self.manager, w, rows, now)
            except Exception as exc:
                out['accounts'][w.id] = {'error': type(exc).__name__}
                continue
            stuck = []
            label = '%s(%s)' % (getattr(w, 'name', w.id), view['name'])
            # 1. a due identity switch held by one reason
            rot = view.get('rotation') or {}
            if rot.get('held') and rot.get('held_min') is not None:
                user = bool(rot.get('user_request'))
                limit = USER_HOLD_LIMIT if user else HOLD_LIMIT
                bounded = (not user) and str(rot['held']).startswith(BOUNDED_HOLDS)
                if not bounded and rot['held_min'] * 60 >= limit:
                    stuck.append('계정 전환 %d분 대기: %s' % (rot['held_min'], rot['held']))
                    self.alert('%s hold %s' % (w.id, rot['held']), '%s: 계정 전환%s이 %d분째 대기 중 · 사유 %s' % (
                        label, '(사용자 요청)' if user else '', rot['held_min'], rot['held']), now)
            # 2. a bot-side stop that did not clear
            reason = view.get('reason')
            if view['paused'] and not view['manual_pause'] and reason in (SCREEN_PAUSES | {'identity_rotation'}):
                first = self.pause_since.get(w.id)
                if not first or first[0] != reason:
                    self.pause_since[w.id] = first = (reason, now)
                if now - first[1] >= PAUSE_LIMIT:
                    minutes = int((now - first[1]) // 60)
                    stuck.append('정지 %d분: %s' % (minutes, reason))
                    self.alert('%s pause %s' % (w.id, reason), '%s: 봇 정지가 %d분째 풀리지 않음 · 사유 %s' % (
                        label, minutes, reason), now)
            else:
                self.pause_since.pop(w.id, None)
            # 3. the automatic first-dungeon entry re-armed again and again
            ep = self.initial.get(w.id)
            if view.get('remote_initial'):
                if not ep or now - ep[1] > INITIAL_GAP:
                    ep = [now, now]
                ep[1] = now
                self.initial[w.id] = ep
                if now - ep[0] >= INITIAL_LIMIT:
                    stuck.append('자동 던전 진입 %d분 반복' % ((now - ep[0]) // 60))
                    rest_until = time.monotonic() + INITIAL_REST
                    if getattr(w, 'initial_entry_failed_until', 0) < rest_until:
                        w.initial_entry_failed_until = rest_until
                    if self.alert('%s initial' % w.id, '%s: 자동 던전 진입(%s)이 %d분째 반복 · 입구를 못 찾는 것으로 보고 30분 쉼' % (
                            label, view.get('remote'), (now - ep[0]) // 60), now):
                        self.initial.pop(w.id, None)
            elif ep and now - ep[1] > INITIAL_GAP:
                self.initial.pop(w.id, None)
            view['stuck'] = stuck
            out['accounts'][w.id] = view
        # 4. the same background error again and again
        repeated = self.errors.repeated(now)
        for key, count in repeated.items():
            self.alert('error ' + key, '관리자 내부 오류 반복 %d번(10분): %s' % (count, key), now)
        out['errors'] = repeated
        out['alerts'] = self.alerts
        path = self.data_dir / FILE
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
        tmp.replace(path)
        return out


def loop(watch):
    time.sleep(60)
    while True:
        try:
            watch.tick()
        except Exception:
            LOG.exception('stuck watch pass failed')
        time.sleep(CHECK_SECONDS)


def start(manager):
    watch = StuckWatch(manager)
    watch.install()
    manager.stuck_watch = watch
    threading.Thread(target=loop, args=(watch,), daemon=True, name='stuck-watch').start()
    return watch
