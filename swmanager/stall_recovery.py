"""Unified stall recovery (2026-12-09, v1.1.0, design 37).

User 2026-12-09: "전체적으로 잡다한 버그가 너무많다 … 계속 동일한 에러잡는데 토큰을 소비해야해" → plan 1 (approved
"1234 순서대로 진행"): instead of one fix per stuck screen, one watchdog that gets every account out of a stall.

Two cases, checked every CHECK_SECONDS for each account:

  W  World Arena result left open: the controller taps 'close result' once per match (token ack), so a missed tap
     waited forever (12-09 14:37 훈익, 11 minutes). After RESULT_RETRY_SECONDS without a World Arena action on a
     verified result frame, the close token is un-acknowledged so the worker's own World Arena step taps again
     (same inert sky point, same thread, same guards). At most RESULT_RETRIES times per match.
  P  Paused for a bot-side reason (unknown screen, transition/loading timeout, unverified navigation …) and the
     existing per-reason recovery has not resumed it for PAUSE_LIMIT seconds, or a World Arena result still open
     STUCK_LIMIT seconds after the last World Arena action: restart the game (force-stop, start, the existing
     relogin flow, which resumes management when the village is seen twice).

A game restart is never done when: the switch `stall_recovery_enabled` is false; the account is manually paused,
emergency-stopped, in a purchase/sale (operation or unresolved row), being logged in by the startup helper or a
relogin; the pause reason is not on the whitelist (sales, crystals, macro test, user pause … stay paused);
the screen is changing (a person may be playing - guild war on 다에 is played by hand); another restart is running;
the account was restarted less than GAP_SECONDS ago or DAILY_LIMIT times today (Korea time).
Each restart is logged ('stall recovery') and reported once through the normal notification channel.
"""
import json
import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

LOG = logging.getLogger('swmanager')
KST = ZoneInfo('Asia/Seoul')
CHECK_SECONDS = 30
PAUSE_LIMIT = 600
RESULT_RETRY_SECONDS = 90
RESULT_RETRIES = 3
STUCK_LIMIT = 600
GAME_GONE_SECONDS = 25     # 2026-12-10: the game is not in front (crashed to the Android home) on two checks -> restart
GONE_GAP_SECONDS = 120     # game-crash restarts have their own budget: a crash right after a restart is restarted again
GONE_DAILY_LIMIT = 12
GAP_SECONDS = 1800
DAILY_LIMIT = 3
# 2026-12-13 다에 (user "하나가 자꾸 안켜지네 확인해서 조치해줘"): MuMu instance hung (process not responding, ADB 'offline');
# the account sat paused adb_disconnected and nothing restarted the instance. Paused that long with ADB still not ready
# -> restart only that instance, wait for Android, relogin (fresh). Own budget.
ADB_LOST_SECONDS = 180
VM_GAP_SECONDS = 900
VM_DAILY_LIMIT = 4
STATIC_SAMPLES = 3
STATIC_SPAN = 100          # seconds the static samples must cover
STATIC_DIFF = 10.0         # mean abs grey difference (0-255) on a 48x27 thumbnail
RECOVERABLE = frozenset({
    'unknown_screen_persisted', 'transition_timeout', 'loading_timeout', 'dimension_screen_unverified',
    'exploration_screen_unverified', 'exploration_transition_unverified', 'exploration_raid_target_unverified',
    'arena_navigation_unverified', 'promotion_close_failed', 'remote_command_timeout', 'activity_unknown_screen',
    'world_arena_entry_screen_required', 'dungeon_target_unverified', 'battle_continue_unverified',
    'battle_continue_checkbox_unverified', 'tower_unknown_screen', 'tower_background_return_unverified',
    'tower_background_open_unverified', 'worker_error:InputUncertain',
    # 2026-12-10: one list for the stall recovery and both startup-helper checks (they had drifted apart). The morning
    # 'world_boss_screen_unverified' was in none of them and held all three accounts from 09:46 on.
    'arena_auto_enable_failed', 'arena_cycle_timeout', 'world_arena_entry_unacknowledged', 'dimension_arena_unverified',
    'dungeon_change_interrupted', 'world_boss_screen_unverified', 'world_boss_count_unverified',
    'world_boss_start_unverified', 'world_boss_transition_unverified'})
# Screen/timeout pauses: no purchase or sale involved ('world_boss_purchase_unverified' stays out on purpose).
SCREEN_PAUSES = RECOVERABLE


def enabled(cfg):
    return cfg.get('stall_recovery_enabled', True) is not False


def paused_since(w):
    """Wall time of the latest '정지:' history entry (engine.pause appends it)."""
    for stamp, text in reversed(list(getattr(w, 'history', []) or [])):
        if isinstance(text, str) and text.startswith('정지: '):
            return stamp
    return None


def last_wa_action(w):
    for stamp, text in reversed(list(getattr(w, 'history', []) or [])):
        if isinstance(text, str) and text.startswith('world_arena_'):
            return stamp, text
    return None, None


def thumb(image):
    try:
        import numpy as np
        return np.asarray(image.convert('L').resize((48, 27)), dtype=np.float32)
    except Exception:
        return None


class Watch:
    def __init__(self, manager, path=None):
        self.manager = manager
        self.path = Path(path or Path(manager.cfg['data_dir']) / 'stall-recovery.json')
        self.samples = {}      # account -> [(last_seen, thumbnail)]
        self.retries = {}      # account -> {match: count}
        self.gone_since = {}   # account -> first check that found the game not in front
        self.busy = set()
        self.lock = threading.Lock()

    # ---- state file -------------------------------------------------------------------------------------
    def load(self):
        try:
            return json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def save(self, data):
        try:
            self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        except OSError:
            LOG.warning('stall recovery state could not be saved')

    def budget(self, account, now, gone=False, vm=False):
        """None if a restart is allowed now, else the reason. Game-crash restarts (gone), instance restarts (vm) and
        stall restarts count separately."""
        today = datetime.fromtimestamp(now, KST).strftime('%Y-%m-%d')
        mine = [r for r in self.load().get(account, []) if bool(r.get('gone')) == gone and bool(r.get('vm')) == vm]
        limit, gap = ((VM_DAILY_LIMIT, VM_GAP_SECONDS) if vm else (GONE_DAILY_LIMIT, GONE_GAP_SECONDS) if gone
                      else (DAILY_LIMIT, GAP_SECONDS))
        if len([r for r in mine if r.get('day') == today]) >= limit:
            return 'daily limit %d reached' % limit
        last = max((r.get('at', 0) for r in mine), default=0)
        if now - last < gap:
            return 'last restart %.0f s ago' % (now - last)
        return None

    def record(self, account, now, why, gone=False, vm=False):
        data = self.load()
        rows = [r for r in data.get(account, []) if now - r.get('at', 0) < 7 * 86400]
        rows.append({'day': datetime.fromtimestamp(now, KST).strftime('%Y-%m-%d'), 'at': now, 'why': why,
                     **({'gone': True} if gone else {}), **({'vm': True} if vm else {})})
        data[account] = rows
        self.save(data)

    # ---- screen ----------------------------------------------------------------------------------------
    def sample(self, w):
        seen, image = getattr(w, 'last_seen', None), getattr(w, 'last_image', None)
        if seen is None or image is None:
            return
        rows = self.samples.setdefault(w.id, [])
        if rows and rows[-1][0] == seen:
            return
        t = thumb(image)
        if t is not None:
            rows.append((seen, t))
            del rows[:-8]

    def static(self, w):
        """True when the last samples cover STATIC_SPAN seconds and barely differ (nobody is playing)."""
        rows = self.samples.get(w.id, [])[-STATIC_SAMPLES:]
        if len(rows) < STATIC_SAMPLES or rows[-1][0] - rows[0][0] < STATIC_SPAN:
            return False
        return all(float(abs(a[1] - b[1]).mean()) < STATIC_DIFF for a, b in zip(rows, rows[1:]))

    # ---- guards ----------------------------------------------------------------------------------------
    def blocked(self, w):
        m = self.manager
        if not enabled(m.cfg):
            return 'disabled'
        if m.emergency.is_set() or w.stop.is_set():
            return 'emergency or stopping'
        if w.store.flag(w.id, 'manual_pause'):
            return 'manual pause'
        if getattr(w, 'operation', None) or w.store.unresolved(w.id):
            return 'purchase/sale to confirm'
        if getattr(w, 'boot_preparing', False):
            return 'login helper running'
        daily = getattr(m, 'daily_startup', None)
        if daily is not None and w.id in getattr(daily, 'busy', ()):
            return 'login helper running'
        return None

    # ---- cases -----------------------------------------------------------------------------------------
    def check(self, w, now):
        self.sample(w)
        # 2026-12-10 user "튕기면 인식해서 다시 켜야해요": the game crashed to the Android home (AppGuard error,
        # 08:35~08:37 all three accounts). Checked for every account, paused or not; two checks in a row
        # (GAME_GONE_SECONDS apart) restart the game. Paused accounts only for whitelisted reasons.
        reason = getattr(w, 'reason', '') or ''
        if (not w.paused.is_set() or reason in RECOVERABLE) and self.game_gone(w):
            first = self.gone_since.setdefault(w.id, now)
            if now - first >= GAME_GONE_SECONDS:
                return self.restart(w, now, 'game not in front %.0f s (%s)' % (
                    now - first, ('paused ' + reason) if w.paused.is_set() else 'running'), gone=True)
            return None
        self.gone_since.pop(w.id, None)
        cycle = getattr(w, 'world_cycle', None)
        stage = (getattr(cycle, 'last_facts', None) or {}).get('stage') if cycle is not None else None
        if cycle is not None and cycle.active and not w.paused.is_set() and stage == 'result':
            at, text = last_wa_action(w)
            if at is not None and now - at >= RESULT_RETRY_SECONDS:
                if self.retry_close(w, cycle, now - at):
                    return 'result_retry'
                if now - at >= STUCK_LIMIT:
                    return self.restart(w, now, 'world arena result open %.0f s' % (now - at))
            return None
        if not w.paused.is_set():
            return None
        reason = getattr(w, 'reason', '') or ''
        if reason == 'adb_disconnected':
            since = paused_since(w)
            if since is None or now - since < ADB_LOST_SECONDS:
                return None
            return self.restart_vm(w, now, 'paused adb_disconnected %.0f min' % ((now - since) / 60))
        if reason not in RECOVERABLE:
            return None
        since = paused_since(w)
        if since is None or now - since < PAUSE_LIMIT:
            return None
        return self.restart(w, now, 'paused %s %.0f min' % (reason, (now - since) / 60))

    def game_gone(self, w):
        """True only when ADB positively shows another app (the Android home) resumed instead of the game."""
        launcher = getattr(getattr(self.manager, 'daily_startup', None), 'launcher', None)
        if launcher is None or self.blocked(w):
            return False
        try:
            package, _ = launcher.resolve_game(w.account)
            lines = launcher.adb_command(w.account, ['shell', 'dumpsys', 'activity', 'activities'], 10).splitlines()
        except Exception:
            return False
        resumed = [line for line in lines if 'mResumedActivity' in line or 'topResumedActivity' in line]
        return bool(resumed) and not any(package in line for line in resumed)

    def retry_close(self, w, cycle, idle):
        runtime = getattr(cycle, 'runtime', None)
        controller = getattr(runtime, 'controller', None)
        data = getattr(controller, 'data', None)
        if not isinstance(data, dict) or data.get('pending_action'):
            return False
        # Re-planning a result frame sets deferred_result again; only safe while the match is still pending
        # (not settled), otherwise the lobby would wait for a settlement that never comes.
        budget = getattr(getattr(controller, 'budget', None), 'data', None) or {}
        if not budget.get('pending'):
            return False
        acked = data.get('acked') or []
        closes = [t for t in acked if isinstance(t, str) and t.endswith(':close')]
        if not closes:
            return False
        token = closes[-1]
        done = self.retries.setdefault(w.id, {})
        if done.get(token, 0) >= RESULT_RETRIES:
            return False
        done[token] = done.get(token, 0) + 1
        try:
            acked.remove(token)
        except ValueError:
            return False
        LOG.info('%s stall recovery: world arena result still open %.0f s after the last action -> close again (%d/%d)',
                 w.id, idle, done[token], RESULT_RETRIES)
        return True

    def restart(self, w, now, why, gone=False):
        reason = self.blocked(w)
        if reason is None and not gone and not self.static(w):
            reason = 'screen changing (someone may be playing)'
        if reason is None:
            reason = self.budget(w.id, now, gone)
        if reason is None:
            with self.lock:
                if self.busy:
                    reason = 'another restart running'
                else:
                    self.busy.add(w.id)
        if reason is not None:
            key = (w.id, reason)
            if getattr(self, '_last_skip', None) != key:
                self._last_skip = key
                LOG.info('%s stall recovery: %s, no restart (%s)', w.id, why, reason)
            return None
        self.record(w.id, now, why, gone)
        self.gone_since.pop(w.id, None)
        LOG.warning('%s stall recovery: %s -> restart game', w.id, why)
        threading.Thread(target=self._restart_job, args=(w, why), daemon=True, name='stall-restart-' + w.id).start()
        return 'restart'

    def restart_vm(self, w, now, why):
        launcher = getattr(getattr(self.manager, 'daily_startup', None), 'launcher', None)
        reason = self.blocked(w) or ('game launcher off' if launcher is None else None) or self.budget(w.id, now, vm=True)
        if reason is None:
            try:
                if launcher.adb_ready(w.account):
                    reason = 'ADB answers again (the worker resumes by itself)'
            except Exception:
                LOG.exception('%s stall recovery: ADB check failed', w.id)
        if reason is None:
            with self.lock:
                if self.busy:
                    reason = 'another restart running'
                else:
                    self.busy.add(w.id)
        if reason is not None:
            key = (w.id, reason)
            if getattr(self, '_last_skip', None) != key:
                self._last_skip = key
                LOG.info('%s stall recovery: %s, no instance restart (%s)', w.id, why, reason)
            return None
        self.record(w.id, now, why, vm=True)
        LOG.warning('%s stall recovery: %s -> restart MuMu instance', w.id, why)
        threading.Thread(target=self._vm_restart_job, args=(w, why), daemon=True, name='vm-restart-' + w.id).start()
        return 'vm_restart'

    def _vm_restart_job(self, w, why):
        m = self.manager
        name = getattr(w, 'name', w.id)
        try:
            daily = m.daily_startup
            launcher = daily.launcher
            stop = getattr(daily, 'stop', None) or w.stop
            launcher.restart_vm(w.account, stop)
            launcher.prepare_android(w.account, lambda: not (m.emergency.is_set() or w.stop.is_set()),
                                     lambda phase, detail: None, stop)
            LOG.info('%s stall recovery: MuMu instance back, Android ready', w.id)
            from . import relogin

            def done(cid, status, detail):
                LOG.info('%s stall recovery: relogin %s · %s', w.id, status, detail)
                self.notify('%s: 단말 응답 없음 자동 복구 · 단말 재시작 (%s) → %s' % (name, why, detail))
                with self.lock:
                    self.busy.discard(w.id)

            relogin.start(m, w, 'vm-%d' % time.time(), done, fresh=True)
            return
        except Exception as exc:
            LOG.exception('%s stall recovery instance restart failed', w.id)
            self.notify('%s: 단말 응답 없음 자동 복구 실패 · %s' % (name, type(exc).__name__))
        with self.lock:
            self.busy.discard(w.id)

    def _restart_job(self, w, why):
        m = self.manager
        name = getattr(w, 'name', w.id)
        try:
            daily = getattr(m, 'daily_startup', None)
            launcher = getattr(daily, 'launcher', None)
            if launcher is None:
                LOG.warning('%s stall recovery: game launcher off, restart skipped', w.id)
                self.notify('%s: 화면이 멈춰 게임 재시작이 필요하지만 게임 실행기가 꺼져 있어 하지 못했습니다 (%s)' % (name, why))
                return
            package, _ = launcher.resolve_game(w.account)
            launcher.adb_command(w.account, ['shell', 'am', 'force-stop', package])
            LOG.info('%s stall recovery: game stopped (%s)', w.id, package)
            time.sleep(3)
            from . import relogin

            def done(cid, status, detail):
                LOG.info('%s stall recovery: relogin %s · %s', w.id, status, detail)
                self.notify('%s: 화면 멈춤 자동 복구 · 게임 재시작 (%s) → %s' % (name, why, detail))
                with self.lock:
                    self.busy.discard(w.id)

            relogin.start(m, w, 'stall-%d' % time.time(), done, fresh=True)
            return
        except Exception as exc:
            LOG.exception('%s stall recovery restart failed', w.id)
            self.notify('%s: 화면 멈춤 자동 복구 실패 · %s' % (name, type(exc).__name__))
        with self.lock:
            self.busy.discard(w.id)

    def notify(self, text):
        m = self.manager
        try:
            data = {'kind': 'progress_report', 'text': '[서머너즈워 자동 복구]\n' + text}
            eid = m.store.event('stall_recovery', data)
            m.notifier.submit(eid, 'stall_recovery', data)
        except Exception:
            LOG.exception('stall recovery notification failed')

    def tick(self, now=None):
        now = time.time() if now is None else now
        out = {}
        for w in list(self.manager.workers):
            try:
                result = self.check(w, now)
                if result:
                    out[w.id] = result
            except Exception:
                LOG.exception('stall recovery check failed for %s', getattr(w, 'id', '?'))
        return out


def start(manager):
    watch = Watch(manager)
    manager.stall_watch = watch

    def loop():
        time.sleep(120)
        while True:
            watch.tick()
            time.sleep(CHECK_SECONDS)
    threading.Thread(target=loop, daemon=True, name='stall-recovery').start()
    LOG.info('stall recovery watch started (enabled=%s)', enabled(manager.cfg))
    return watch
