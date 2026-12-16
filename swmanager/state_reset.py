"""Per-account / all-accounts state reset (2026-11-24 user item 5).

User: "근본적으론 1~4번 모두 개선하되 비상상황을 위해 모든 상황에 대처하기위해 계정별/전체 상태를
리셋하는 버튼이 필요해보임"

A reset clears every *in-progress* controller state that can survive a restart and pull an
account back into an old window or block it: World Arena batch/pending match, Challenge/SWC
ownership and request chain, normal/dimension Arena requests, activity transitions, Trial,
Inferas, exploration, World Boss, mailbox and daily-mission jobs, remote request ticket and
the pause. Afterwards the account starts over from the screen it is on (normal management).

Kept on purpose: purchase/sale records (an unconfirmed trade is never erased: the reset then
leaves that account paused with the trade for review), match/win history, settings, profiles.
No game input is sent by the reset itself.
"""
import logging
import time

LOG = logging.getLogger('swmanager')


def _disable(cycle, **extra):
    task = getattr(cycle, 'task', None)
    if not isinstance(task, dict):
        return
    task.update(enabled=False, phase='reset', reset_at=time.time(), **extra)
    for key in ('start_requested', 'stop_requested', 'next_request', 'next_action', 'unknown_since',
                'operation_pending', 'deferred', 'request'):
        task.pop(key, None)
    save = getattr(cycle, 'save', None)
    if save:
        save()


def reset_worker(worker):
    """Clear one account's in-progress state. Returns a short Korean summary."""
    w = worker
    cleared = []
    with w.control:
        # 2026-12-12 16:57 옥절: a reset away from any reward screen kept the 13:44 sale-only record forever
        # (reset_kept_unresolved_operation). A sale cannot be replayed once its reward screen is gone: retain it
        # as unverified (the same rule as an explicit arena/dungeon request). Purchases are never touched.
        try:
            retire = getattr(w, 'retire_stale_sale_on_request', None)
            if retire and w.store.unresolved(w.id) and retire():
                cleared.append('미확인 판매(보상 화면 없음 → 미검증 보관)')
        except Exception:
            LOG.exception('%s stale sale retire on reset failed', w.id)
        unresolved = bool(w.operation or w.store.unresolved(w.id))
        # World Arena: drop the batch and any pending/unsettled match (history stays).
        world = getattr(w, 'world_cycle', None)
        if world is not None:
            runtime = getattr(world, 'runtime', None)
            if runtime is not None:
                c = runtime.controller
                c.budget.data['pending'] = None
                c.data['pending_action'] = None
                c.data['deferred_result'] = None
                runtime.pending = None
                runtime.queue_blocked = True
                world.task['controller'] = c.data
            else:
                saved = world.task.get('controller') or {}
                if saved.get('budget'):
                    saved['budget']['pending'] = None
                saved['pending_action'] = None
                saved['deferred_result'] = None
            for key in ('batch_request', 'dungeon_service', 'automation_blocked', 'last_stall', 'preparing'):
                world.task.pop(key, None)
            # 2026-11-26 08:46: 다에 reset kept budget.completed=30 from the dropped batch while the day
            # journal had 0 -> the next manager start died on world_arena_budget_history_mismatch.
            try:
                from .world_arena_live import day as _day
                played = world.journal.summary(world.task.get('day') or _day(), w.id)['played']
                budget = (runtime.controller.budget.data if runtime is not None
                          else (world.task.get('controller') or {}).get('budget'))
                if isinstance(budget, dict):
                    budget.update(completed=played, results=[], pending=None, limit=30)
                    budget.pop('until_empty', None)
                if runtime is None and isinstance(world.task.get('controller'), dict):
                    world.task['controller']['budget'] = budget
            except Exception:
                LOG.exception('%s world arena budget realign on reset failed', w.id)
            world.stall_release = False
            _disable(world, no_more_matches=True)
            cleared.append('월드아레나')
        _clear_jobs(w, unresolved, cleared, '상태 리셋')
        if unresolved:
            # Never erase an unconfirmed purchase/sale: leave it paused for review.
            w.pause('reset_kept_unresolved_operation')
            detail = '상태 리셋 · 미확인 구매/판매 기록은 보존(확인 필요)'
        else:
            if w.store.flag(w.id, 'manual_pause') not in (None, False):
                w.store.flag(w.id, 'manual_pause', False)
            w.reason = ''
            if not w.emergency.is_set():
                w.resume()
            detail = '상태 리셋 완료 · 메인 화면으로 복귀 후 일반 관리'
        w.history.append((time.time(), detail))
        if not unresolved:
            start_home(w)
    LOG.warning('%s state reset: %s (%s)', w.id, detail, ', '.join(cleared))
    return w.name + ': ' + detail


def _clear_jobs(w, unresolved, cleared, why):
    """Normal/dimension Arena, the screen jobs, the remote ticket and navigation expectations."""
    arena = getattr(w, 'arena_cycle', None)
    if arena is not None:
        ticket = arena.request
        if ticket and ticket.get('callback'):
            ticket['callback'](ticket['id'], 'cancelled', w.name + ': ' + why)
        arena.request = None
        if getattr(arena, 'deferred', None):
            arena.cancel_deferred(why)
        arena.pending_start = arena.auto_clicked = arena.reward_clicked = False
        arena.set_phase('')
        arena.save_context()
        cleared.append('아레나')
    for name, label in (('dimension_arena', '차원아레나'), ('activity', '전환 요청'), ('tower_cycle', '시험의탑'),
                        ('dimension_cycle', '차원(인페라스)'), ('exploration_cycle', '탐색'),
                        ('world_boss', '월드보스'), ('mailbox_cycle', '우편함'), ('daily_cycle', '일일미션'),
                        ('village_cycle', '상점·건물')):
        cycle = getattr(w, name, None)
        if cycle is None:
            continue
        if name == 'exploration_cycle' and unresolved:
            continue            # its trade evidence stays with the unresolved operation
        _disable(cycle)
        cleared.append(label)
    ticket = getattr(w, 'remote_ticket', None)
    if ticket and ticket.get('callback'):
        try:
            ticket['callback'](ticket['id'], 'cancelled', w.name + ': ' + why)
        except Exception:
            LOG.exception('%s reset: ticket callback failed', w.id)
    w.remote_ticket = None
    w.expected = None
    w.startup_route = None
    w.store.flag(w.id, 'dungeon_change_pending', False)


def fresh_game(worker, why):
    """User 2026-12-10 "튕겨서 재로그인하면 기존에 돌고있던 던전이나 수행했던게 아니라 A로 다시 돌아가서
    처음부터 처리해야지": after the game was (re)started -- crash restart, stall restart, startup helper launching a
    closed game -- the jobs that were running in the old game are dropped and the game-start order (mailbox ->
    exploration -> Death 30 -> World Boss 3 -> Arena wings, design 19) starts over.

    Kept: the World Arena batch (the order already waits for it), Challenge ownership, purchase/sale records (an
    unresolved trade keeps its exploration evidence), the pause itself (the caller resumes), history and settings.
    The order itself is armed by the caller once the login reached the village (arm_order). No game input.
    Returns the cleared job labels."""
    import contextlib
    w = worker
    cleared = []
    with getattr(w, 'control', None) or contextlib.nullcontext():
        unresolved = bool(getattr(w, 'operation', None) or w.store.unresolved(w.id))
        _clear_jobs(w, unresolved, cleared, '게임 재시작')
    LOG.warning('%s fresh game (%s): old jobs cleared (%s)', w.id, why, ', '.join(cleared) or '-')
    return cleared


def arm_order(worker, settings, run_id):
    """Start the game-start order (design 19) after a fresh login, when it is on."""
    if not (settings or {}).get('morning_routine'):
        return False
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from .morning_routine import arm
    arm(worker, datetime.now(ZoneInfo('Asia/Seoul')).date().isoformat(), run_id)
    return True


def reset_all(manager):
    return [reset_worker(w) for w in manager.workers]


# --- return to the main screen after a reset (2026-11-24 user: "상태리셋을 할때 메인화면으로
# 회귀하도록") -------------------------------------------------------------------------------
HOME_SECONDS = 240
TAP_GAP = 1.5


def start_home(worker):
    """Arm the return: mode screens (World Arena / Challenge / SWC lobby or result) are left
    here; ordinary screens go through the existing ActivityTransition ('home' goal)."""
    w = worker
    w.reset_home = {'until': time.monotonic() + HOME_SECONDS, 'last': -1e9, 'home': 0}
    try:
        w.activity.request('reset-home-' + w.id, 'home',
                           lambda cid, status, detail: w.history.append((time.time(), detail)))
    except ValueError as exc:
        LOG.warning('%s reset: main-screen route not started: %s', w.id, exc)


def _mode_screen(w, image):
    """(label, full-resolution point) of a verified exit/close control on a mode screen."""
    from .world_arena_live import WorldVision
    vision = getattr(w, '_reset_world_vision', None)
    if vision is None:
        vision = w._reset_world_vision = WorldVision(w.rec.path.parent, w.rec.energy_bank)
    f = vision.facts(image)
    if f.get('stage') == 'lobby':
        return 'reset_leave_world_arena', [round(950 * image.width / 1000), round(514 * image.height / 562)]
    # 2026-12-09 v1.2.0: Challenge/SWC mode screens removed with the feature (archive/swc-challenge-20261209.zip).
    return None


def home_tick(worker, image, now):
    """Called every worker tick while a reset return is armed. True = handled this frame."""
    w = worker
    h = getattr(w, 'reset_home', None)
    if not h:
        return False
    if now > h['until']:
        w.reset_home = None
        LOG.warning('%s reset: main screen not reached in %ds; normal management continues', w.id, HOME_SECONDS)
        return False
    if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():
        return False
    o = w.rec.recognize(image)
    if o.state == 'dungeon_home':
        h['home'] += 1
        if h['home'] >= 2:
            w.reset_home = None
            w.history.append((time.time(), '상태 리셋 · 메인 화면 복귀 확인'))
            LOG.info('%s reset: main screen reached', w.id)
        return False
    h['home'] = 0
    try:
        found = _mode_screen(w, image)
    except Exception:
        LOG.exception('%s reset: mode screen check failed', w.id)
        return False
    if not found:
        return False                        # ordinary screens: ActivityTransition routes home
    if now - h['last'] < TAP_GAP:
        return True
    fresh = w.device.capture()
    again = _mode_screen(w, fresh)
    if not again or again[0] != found[0]:
        return True                         # changed since: look again next frame
    label, point = again
    try:
        w.device.tap(point)
    except Exception as exc:
        LOG.info('%s reset: %s deferred: %s', w.id, label, exc)
        return True
    h['last'] = now
    w.history.append((time.time(), label))
    LOG.info('%s reset: action=%s', w.id, label)
    return True
