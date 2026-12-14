"""카톡 'N번 재로그인' (2026-12-05, 세 계정 공통 · 설계 10·19).

사용자 2026-12-05: "로그인만료는 내가 직접 로그인한케이스라. 차라리 카톡에다가 재로그인기능을 구현해줄래".
폰으로 같은 계정에 로그인하면 PC 게임에 '로그인이 만료되었습니다' 창이 뜬다. 관리자는 이 창을 스스로 누르지 않는다
(폰으로 하는 중에 PC가 다시 로그인하면 폰이 튕김). 소유자가 카톡으로 요청할 때만 그 계정을

  만료 창 '확인' → Hive 계정 선택 화면에서 그 계정(summoner_name) 줄 → 기존 접속 도우미(시작·공지·우편·광고 닫기)

순서로 다시 로그인하고, 마을(또는 기존 게임 화면)이 두 번 확인되면 관리를 재개한다.
입력은 startup_login.run의 규칙(같은 판독 2번 + 입력 직전 새 화면 재확인) 그대로. '다른 계정으로 로그인'·계정 삭제 X는
누르지 않으며, 목록에 그 계정이 없으면 누르지 않고 실패를 보고한다. 구매·판매 결과 미확인이면 시작하지 않는다.
"""
import logging
import re
import threading
import time

from .mumu_launcher import LaunchError

LOG = logging.getLogger(__name__)
ACTIONS = frozenset({'relogin_confirm', 'relogin_select'})
LABELS = {'relogin_confirm': '로그인 만료 확인', 'relogin_select': '계정 선택', 'startup_start': '게임 시작',
          'startup_notice_close': '공지 닫기', 'startup_notice_today': '오늘 공지 숨김', 'startup_mail_close': '우편함 닫기',
          'login_close_promotion': '광고 닫기', 'startup_download_accept': '추가 데이터 받기',
          'startup_update_confirm': '업데이트 확인', 'startup_store_update': '스토어 업데이트', 'startup_store_play': '업데이트 후 실행',
          'startup_store_promo_later': '플레이 패스 안내 닫기',
          'startup_npc_next': '새 기능 안내 넘기기'}
TIMEOUT = 600
MISSING_LIMIT = 3          # 계정 선택 화면에 그 계정이 없다는 판독이 이만큼 이어지면 실패
RUNNING = set()
LOCK = threading.Lock()


def _norm(text):
    return re.sub(r'\s+', '', str(text or ''))


def _box(line):
    words = line.get('words') or []
    if not words:
        return None
    try:
        return (min(w['x'] for w in words), min(w['y'] for w in words),
                max(w['x'] + w['width'] for w in words), max(w['y'] + w['height'] for w in words))
    except (KeyError, TypeError, ValueError):
        return None


def _point(box, size):
    """startup_login의 1000×562 좌표. 5 단위로 맞춰 같은 정지 화면의 두 판독이 같은 값이 되게 한다."""
    x1, y1, x2, y2 = box
    width, height = size
    snap = lambda v: int(round(v / 5.0)) * 5
    return [snap((x1 + x2) / 2 * 1000 / width), snap((y1 + y2) / 2 * 562 / height)]


def read(image, name, lines, hive_id=None):
    """OCR 줄 → 재로그인 화면 판독. 모르는 화면이면 {} (기존 접속 도우미 판독으로 넘어감)."""
    rows = [(_norm(line.get('text')), _box(line)) for line in lines or []]
    rows = [(t, b) for t, b in rows if t and b]
    width, height = image.size
    message = next((b for t, b in rows if '로그인이만료' in t), None)
    if message:
        cx = (message[0] + message[2]) / 2
        buttons = [b for t, b in rows if t == '확인' and message[3] < b[1] < message[3] + height * .4
                   and abs((b[0] + b[2]) / 2 - cx) < width * .15]
        facts = {'state': 'relogin_expired'}
        if len(buttons) == 1:
            facts.update(startup_action='relogin_confirm', startup_xy=_point(buttons[0], image.size))
        return facts
    header = next((b for t, b in rows if '로그인할계정을선택' in t), None)
    if header:
        below = [(t, b) for t, b in rows if b[1] > header[3] and '다른계정' not in t]
        key = _norm(name)
        mine = [b for t, b in below if key and (t == key or t.startswith(key + '('))]
        if not mine and hive_id:
            mine = [b for t, b in below if t.lower() == _norm('HiveID:' + str(hive_id)).lower()]
        facts = {'state': 'relogin_account_select',
                 'accounts': sorted(t for t, _ in below if re.fullmatch(r'.+\(.+\)', t))}
        if len(mine) == 1:
            facts.update(startup_action='relogin_select', startup_xy=_point(mine[0], image.size))
        return facts
    return {}


def hook(w, ocr=None):
    """startup_login.run(extra=...)에 넘기는 판독기. 그 계정이 없는 계정 선택 화면이 이어지면 실패로 끝낸다."""
    if ocr is None:
        from .daily_missions import ocr_lines as ocr
    name = str(w.account.get('summoner_name') or getattr(w, 'name', '') or '')
    hive_id = w.account.get('hive_id')
    missing = [0]

    def extra(image):
        try:
            lines = ocr(image)
        except Exception as exc:
            LOG.warning('%s relogin OCR failed: %s', w.id, type(exc).__name__)
            return {}
        facts = read(image, name, lines, hive_id)
        if facts.get('state') == 'relogin_account_select' and not facts.get('startup_action'):
            missing[0] += 1
            if missing[0] >= MISSING_LIMIT:
                shown = ', '.join(facts.get('accounts') or []) or '읽은 계정 없음'
                raise LaunchError('계정 선택 화면에 %s 없음(%s) · 직접 로그인 필요' % (name, shown))
        elif facts:
            missing[0] = 0
        return facts
    return extra


def start(manager, w, cid, callback, *, transport=None, ocr=None, timeout=TIMEOUT, fresh=False):
    """요청 1건 시작(검증은 호출 스레드에서, 화면 작업은 별도 스레드). 거절은 ValueError."""
    daily = getattr(manager, 'daily_startup', None)
    with LOCK:
        if w.id in RUNNING:
            raise ValueError('이미 재로그인 진행 중입니다')
        if manager.emergency.is_set():
            raise ValueError('관리자 긴급정지 중입니다. 재개를 먼저 요청해 주세요.')
        if getattr(w, 'operation', None) or w.store.unresolved(w.id):
            raise ValueError('이전 구매·판매 결과 확인이 필요해 재로그인하지 않습니다')
        if getattr(w, 'boot_preparing', False) or (daily is not None and w.id in daily.busy):
            raise ValueError('접속 도우미가 게임 접속을 진행 중입니다 · 잠시 뒤 현황을 확인하세요')
        RUNNING.add(w.id)
        if daily is not None:
            with daily.lock:
                daily.busy.add(w.id)          # 아침 접속 도우미가 같은 계정을 동시에 잡지 않게
        w.boot_preparing = True               # 일반 관리 입력 정지(engine._tick은 바로 돌아감)
        w.boot_login_only = False
    thread = threading.Thread(target=_job, args=(manager, w, cid, callback, transport, ocr, timeout, fresh),
                              daemon=True, name='relogin-' + w.id)
    thread.start()
    return thread


def _job(manager, w, cid, callback, transport, ocr, timeout, fresh=False):
    from .startup_login import run as login
    daily = getattr(manager, 'daily_startup', None)
    name = str(w.account.get('summoner_name') or getattr(w, 'name', '') or w.id)
    stop = getattr(daily, 'stop', None) or w.stop
    taps = []

    def allowed():
        return not (manager.emergency.is_set() or w.stop.is_set() or stop.is_set())

    def progress(phase, detail):
        action = w.history[-1][1] if w.history else ''
        taps.append(action)
        LOG.info('%s relogin step: %s', w.id, LABELS.get(action, detail))

    ok = False
    run_id = 'relogin-' + time.strftime('%Y%m%d-%H%M%S')
    try:
        LOG.info('%s relogin requested (command %s)', w.id, cid)
        if fresh:
            # 2026-12-10 user: a crash/stall restart starts the game over -> the old game's jobs are dropped and the
            # game-start order runs from the mailbox once the login is done (state_reset.fresh_game, design 37).
            from .state_reset import fresh_game
            try:
                fresh_game(w, 'relogin ' + cid)
            except Exception:
                LOG.exception('%s fresh game reset failed; relogin continues', w.id)
        launcher = getattr(daily, 'launcher', None)
        if launcher is not None and transport is None:
            # 게임이 꺼져 있으면 켠다(실행 중인 게임은 건드리지 않음 — mumu_launcher.open_game 규칙).
            try:
                launcher.open_game(w.account, allowed, lambda phase, detail: None)
            except Exception as exc:
                LOG.warning('%s relogin: game launch check failed: %s', w.id, exc)
        login(w, manager.cfg, allowed, progress, stop, transport=transport, timeout=timeout,
              extra=hook(w, ocr), extra_actions=ACTIONS, run_id=run_id)
        ok = True
        if fresh:
            from .state_reset import arm_order
            if arm_order(w, getattr(daily, 'settings', None), run_id):
                taps.append('order_armed')
    except LaunchError as exc:
        detail = str(exc)
    except Exception as exc:
        LOG.exception('%s relogin failed', w.id)
        detail = '재로그인 오류 · ' + type(exc).__name__
    finally:
        w.boot_preparing = False
        with LOCK:
            RUNNING.discard(w.id)
        if daily is not None:
            with daily.lock:
                daily.busy.discard(w.id)
    if not ok:
        LOG.warning('%s relogin failed: %s', w.id, detail)
        callback(cid, 'failed', '%s: 재로그인 실패 · %s' % (name, detail))
        return
    steps = [LABELS.get(a, a) for a in taps if a and a != 'order_armed']
    if 'order_armed' in taps:
        steps.append('접속 순서 처음부터(우편함→탐색→던전→월드보스→아레나)')
    done = ' → '.join(steps) if steps else '이미 게임 화면 · 로그인 입력 없음'
    resumed = '관리 재개'
    try:
        if w.paused.is_set() or w.store.flag(w.id, 'manual_pause'):
            if hasattr(manager, 'resume_worker'):
                manager.resume_worker(w)
            else:
                w.resume()
        else:
            resumed = '관리 계속'
    except ValueError as exc:
        resumed = '관리 재개 실패 · ' + str(exc)
    LOG.info('%s relogin done: %s · %s', w.id, done, resumed)
    callback(cid, 'succeeded', '%s: 재로그인 완료 (%s) · %s' % (name, done, resumed))
