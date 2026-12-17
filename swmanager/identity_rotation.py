"""Two game accounts on one emulator slot, rotated by the manager (design 40, 2026-12-09).

User 2026-12-09 18:0x: "희옥이랑 훈익은 3번계정으로 관리할건데 둘다 제어를 하기위해 너가 알아서 관리하도록 해줄래 ?
아이디는 저 무무세션에 다 기록되어있어서 로그인변경은 왼쪽상단의 프로필눌러서 하면되거든 ? 별도로 비번입력할필요는없고
중요한건 날개, 번개, 붉은번개, 월드아레나, 월드보스 등을 … 한시간주기로 왔다갔다하면서 관리해야할거아니야
월드아레나는 돌리면 30판동안에는 안넘어가도록".

An account entry with ``"identity_rotation": {"enabled": true, "minutes": 60}`` and ``identities`` (design 36) is
rotated between its own game account ('default') and each identity, in that order:

- Rotation tick (every 60 s): after ``minutes`` on one game account, switch to the next one, but never while that slot
  is busy: World Arena batch (the whole 30), a World Arena daily start not yet tried, game-start routine, red-energy
  (dimension) batch, World Boss, arena drain, a remote request, sale/purchase result, login helper, manual stop.
  A game account whose World Arena daily start is due and not done is visited early (after MIN_DWELL).
- Switch (in-game, verified screens only, startup_login rules: two equal reads + a fresh matching frame before a tap):
  village (nickname = current account, read from the name plate) -> profile picture -> game settings
  '다른 계정 로그인' -> account list: the target row by its Hive ID (OCR reads 희옥 as 회옥) -> the row is
  highlighted (yellow border) -> '선택 완료' -> game reload (download, notice, Touch to Start, mailbox, ads: the
  existing login route) -> village. '기록 삭제', '로그아웃' and purchase buttons are never pressed. No password.
- Then the village name plate must read the target account; game-identity.json is rewritten and the manager restarts
  (game_identity.request_restart: waits until no account is inside a World Arena match). The worker stays stopped
  until then, so nothing runs with the wrong account's records.
- After the restart the game-start routine (mailbox -> exploration -> dungeon 30 -> World Boss 3 -> arena wings) is
  armed once per game account per day, like any game login of the startup helper (design 19).

State: data-runtime/identity-rotation.json. Switch off: ``identity_rotation.enabled: false`` (config only).
"""
import json
import logging
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

LOG = logging.getLogger('swmanager')
KST = ZoneInfo('Asia/Seoul')
FILE = 'identity-rotation.json'
CHECK_SECONDS = 60
DEFAULT_MINUTES = 60
MIN_DWELL = 15 * 60          # an early visit (other account's World Arena due) still waits this long
FAIL_BACKOFF = 30 * 60
DAILY_FAIL_LIMIT = 4
SWITCH_TIMEOUT = 600
CHANGED_GAP = 0.8         # design 41: next input 0.8 s after the screen changed (unchanged screen: 5 s)
POLL_SECONDS = 0.25       # design 41: read again after 0.25 s (login route default 1 s)
MISSING_LIMIT = 3
PROFILE_XY = (60, 52)        # 1000x562: the profile picture left of 'LV100 MAX' (village, 1920x1080 115,100)
FOLD_XY = (934, 79)          # 1000x562: the repeat window's fold button (profile action close_repeat_world 1793,152)
# 2026-12-09 19:1x: a normal dungeon repeat keeps its window open (state 'running') almost all the time, so
# 'village only' held the rotation for 50 min. A running normal dungeon may be left: the job folds the window first.
SWITCH_STATES = frozenset({'dungeon_home', 'running'})
# 2026-12-14 16:22 희옥: the user switch waited on an Inferas window left open after the batch was stopped
# ('dimension:stop' keeps the battle); its fold button is the same one (tower_fold_dimension 934,81). Only a user
# request leaves an Inferas window; the hourly rotation still waits for it.
USER_SWITCH_STATES = SWITCH_STATES | {'dimension_running'}
USER_TTL = 3 * 3600         # design 42: a user switch request lives 3 hours
USER_RETRY = 120             # design 42: a failed user switch is tried once more after 2 min
USER_FAIL_LIMIT = 2
STATE_LOCK = threading.Lock()   # the tick and user requests both rewrite identity-rotation.json
ACTIONS = frozenset({'identity_profile', 'identity_other_login', 'identity_pick', 'identity_confirm',
                     'identity_fold', 'relogin_select'})
RUNNING = set()
LOCK = threading.Lock()


# ------------------------------------------------------------------------------------------------ configuration
def settings(account):
    raw = (account or {}).get('identity_rotation') or {}
    return raw if isinstance(raw, dict) and raw.get('enabled') else None


def order(account):
    return ['default', *sorted((account or {}).get('identities') or {})]


def current_key(account):
    return (account or {}).get('identity') or 'default'


def target_of(account, key):
    """(summoner name, hive id) of one game account of this slot."""
    if key == 'default':
        return (account.get('default_summoner_name') or account.get('summoner_name'),
                account.get('default_hive_id') or account.get('hive_id'))
    entry = (account.get('identities') or {}).get(key) or {}
    return entry.get('summoner_name'), entry.get('hive_id')


def today():
    return datetime.now(KST).strftime('%Y-%m-%d')


# ------------------------------------------------------------------------------------------------ state file
def state_path(data_dir):
    return Path(data_dir) / FILE


def load(data_dir):
    try:
        value = json.loads(state_path(data_dir).read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data_dir, value):
    state_path(data_dir).write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding='utf-8')


# ------------------------------------------------------------------------------------------------ screen reading
def _norm(text):
    """Spaces and OCR punctuation noise out ('선택 완료|', 'Hive ID •. kkang0049')."""
    return re.sub(r"[\s|'`•.,:;]+", '', str(text or ''))


def _box(line):
    words = line.get('words') or []
    try:
        return (min(w['x'] for w in words), min(w['y'] for w in words),
                max(w['x'] + w['width'] for w in words), max(w['y'] + w['height'] for w in words))
    except (KeyError, TypeError, ValueError):
        return None


def _point(box, size):
    x1, y1, x2, y2 = box
    width, height = size
    snap = lambda v: int(round(v / 5.0)) * 5
    return [snap((x1 + x2) / 2 * 1000 / width), snap((y1 + y2) / 2 * 562 / height)]


def highlighted(image, hive_box):
    """The selected row of the in-game account list has a yellow border (12-09 capture: 0.057 vs 0.0)."""
    import numpy as np
    x1, y1, _, _ = hive_box
    sx = image.size[0] / 1920.0
    sy = image.size[1] / 1080.0
    left, right = int(x1 - 58 * sx), int(x1 - 23 * sx)
    top, bottom = int(y1 - 90 * sy), int(y1 + 70 * sy)
    if left < 0 or top < 0:
        return False
    strip = np.asarray(image.convert('RGB').crop((left, top, right, bottom))).astype(int)
    if not strip.size:
        return False
    yellow = ((strip[..., 0] > 200) & (strip[..., 1] > 170) & (strip[..., 2] < 120)).mean()
    return float(yellow) >= .03


def read_switch(image, lines, hive_id):
    """OCR lines -> facts for the two in-game switch screens, {} for any other screen."""
    rows = [(_norm(line.get('text')), _box(line)) for line in lines or []]
    rows = [(t, b) for t, b in rows if t and b]
    texts = {t for t, _ in rows}
    # Game settings ('계정' tab): the '다른 계정 로그인' button.
    if any('게임설정' in t for t in texts):
        other = [b for t, b in rows if '다른계정로그인' in t]
        if len(other) == 1 and not any('계정선택' in t for t in texts):
            return {'state': 'identity_settings', 'startup_action': 'identity_other_login',
                    'startup_xy': _point(other[0], image.size)}
        return {'state': 'identity_settings'}
    # In-game account list: '계정 선택' title + '선택 완료' button; rows carry 'Hive ID : <id>'.
    done = [b for t, b in rows if '선택완료' in t]
    if any('계정선택' in t for t in texts) and len(done) == 1:
        done = done[0]
        key = 'hiveid' + _norm(hive_id).lower()
        mine = [b for t, b in rows if hive_id and t.lower() == key]
        ids = sorted(t[6:] for t in texts if t.lower().startswith('hiveid'))
        facts = {'state': 'identity_account_list', 'accounts': ids}
        if len(mine) == 1:
            if highlighted(image, mine[0]):
                facts.update(selected=True, startup_action='identity_confirm', startup_xy=_point(done, image.size))
            else:
                facts.update(selected=False, startup_action='identity_pick', startup_xy=_point(mine[0], image.size))
        return facts
    return {}


def reader(w, target, current, templates, ocr=None):
    """startup_login.run(extra=...) reader for one switch: village(current) -> profile, the two switch screens,
    the Hive title-screen list (relogin.read by Hive ID). The target's village returns {} so the login route
    finishes there."""
    from .game_identity import learnable, read_name
    from .mumu_launcher import LaunchError
    from .relogin import read as hive_read
    from .startup_login import screen
    if ocr is None:
        from .daily_missions import ocr_lines as ocr
    name, hive_id = target
    missing = [0]
    seen_text = {}          # 2026-12-09 speed (design 41): OCR once per unchanged screen (0.9 s per read)

    def read_text(image):
        import hashlib
        small = image.convert('L').resize((160, 90))
        key = hashlib.sha1(bytes(v // 16 for v in small.tobytes())).hexdigest()
        if key not in seen_text:
            if len(seen_text) > 8:
                seen_text.clear()
            seen_text[key] = ocr(image)
        return seen_text[key]
    left = [False]          # True once the account list was seen: never fold anything of the target account

    def extra(image):
        facts = screen(w, image)
        if ((facts.get('state') == 'running' and facts.get('existing_game') or facts.get('state') == 'dimension_running')
                and not left[0]):
            return {'state': 'identity_repeat_window', 'startup_action': 'identity_fold', 'startup_xy': list(FOLD_XY)}
        if facts.get('state') == 'dungeon_home':
            key, score, _ = read_name(image, templates)
            if key is None and learnable(getattr(w, 'account', None) or {}, templates, image, score)[0] == current:
                key = current     # 12-10 renamed account without a name picture: the plate shows no other name
            if key == current:
                return {'state': 'identity_village', 'nickname': key, 'startup_action': 'identity_profile',
                        'startup_xy': list(PROFILE_XY)}
            return {}          # target (or unreadable): the login route ends here; the caller checks the name
        if facts.get('startup_action'):
            return {}          # a screen the login route already knows (download, notice, start, mail, ads)
        try:
            lines = read_text(image)
        except Exception as exc:
            LOG.warning('%s identity switch OCR failed: %s', w.id, type(exc).__name__)
            return {}
        found = read_switch(image, lines, hive_id) or hive_read(image, name, lines, hive_id)
        if found.get('state') == 'identity_account_list':
            left[0] = True
        if found.get('state') in ('identity_account_list', 'relogin_account_select') and not found.get('startup_action'):
            missing[0] += 1
            if missing[0] >= MISSING_LIMIT:
                raise LaunchError('계정 목록에 %s(%s) 없음 · 목록 %s' % (name, hive_id, found.get('accounts')))
        elif found:
            missing[0] = 0
        return found
    return extra


# ------------------------------------------------------------------------------------------------ busy checks
def wa_marker(manager, worker):
    from .wa_daily_auto import load, marker_path
    return load(marker_path(manager)).get(marker_key(worker.account)) or {}


def marker_key(account, key=None):
    key = current_key(account) if key is None else key
    return account['id'] if key == 'default' else account['id'] + '#' + key


def wa_played(data_dir, account, key, day):
    import sqlite3
    base = Path(data_dir)
    path = base / 'world-arena.sqlite3' if key == 'default' else base / ('identity-' + key) / 'world-arena.sqlite3'
    if not path.is_file():
        return 0
    try:
        with sqlite3.connect(str(path)) as c:
            return int(c.execute('select count(*) from rta_matches where account=? and day=?',
                                 (account['id'], day)).fetchone()[0])
    except sqlite3.Error:
        return 0


def wa_pending(manager, account, key, now=None):
    """The World Arena daily start of game account `key` is due today and not yet done/used."""
    from .wa_daily_auto import due, load, marker_path
    now = now or datetime.now(KST)
    if not due(account, now):
        return False
    day = now.astimezone(KST).strftime('%Y-%m-%d')
    mark = load(marker_path(manager)).get(marker_key(account, key)) or {}
    if mark.get('day') == day and mark.get('done'):
        return False
    return wa_played(manager.cfg['data_dir'], account, key, day) < 30


def user_switch_pending(w, now=None):
    """2026-12-14 16:13 희옥: the user asked for 칸다소바 at 16:08; right after the arena wings the automatic Inferas
    batch (red energy >= 100) started and the switch waited for it again. New automatic work does not start while a
    user switch request is pending (live, not expired, not to the current account)."""
    cfg = getattr(w, 'cfg', None) or {}
    if not settings(getattr(w, 'account', None)) or not cfg.get('data_dir'):
        return False
    try:
        row = load(cfg['data_dir']).get(w.id) or {}
    except Exception:
        return False
    req = row.get('user_request') or {}
    now = time.time() if now is None else now
    return bool(req.get('to') and req.get('to') != current_key(w.account) and now - req.get('at', 0) <= USER_TTL)


def busy(manager, w, user=False):
    """None when the slot may switch now, else why not. `user`: a user switch request (design 42) does not wait for
    the current account's World Arena daily start or its game-start routine."""
    from . import morning_routine
    if manager.emergency.is_set():
        return 'emergency stop'
    if w.paused.is_set() or w.stop.is_set():
        return 'paused: ' + str(getattr(w, 'reason', '') or '')
    if w.store.flag(w.id, 'manual_pause'):
        return 'manual pause'
    if getattr(w, 'operation', None) or w.store.unresolved(w.id):
        return 'sale/purchase result'
    if getattr(w, 'boot_preparing', False):
        return 'login helper'
    daily = getattr(manager, 'daily_startup', None)
    if daily is not None and w.id in daily.busy:
        return 'login helper'
    if getattr(manager, '_identity_restart', False):
        return 'restart pending'
    world = getattr(w, 'world_cycle', None)
    if world is not None and (world.active or (world.task or {}).get('start_requested')):
        return 'world arena batch'
    if not user and world is not None and wa_pending(manager, w.account, current_key(w.account)):
        return 'world arena daily start not tried yet'
    if not user and morning_routine.active(w):
        return 'game start routine: ' + str(morning_routine.task(w).get('phase'))
    if getattr(w.dimension_cycle, 'active', False):
        return 'red energy (dimension) batch'
    # 2026-12-17: the village chores own the screen for a minute or two; a switch in the middle loses them for the day
    # on this slot (window 3 is rarely idle between World Arena batches).
    exploration = getattr(w, 'exploration_cycle', None)
    if exploration is not None and getattr(exploration, 'active', False):
        return 'exploration'
    for name, label in (('mailbox_cycle', 'mailbox'), ('daily_cycle', 'daily missions'), ('village_cycle', 'village shop')):
        cycle = getattr(w, name, None)
        if cycle is not None and (getattr(cycle, 'task', None) or {}).get('enabled'):
            return label
    if getattr(getattr(w, 'dimension_arena', None), 'task', {}).get('enabled'):
        return 'dimension arena'
    if getattr(w.world_boss, 'active', False):
        return 'world boss'
    tower = getattr(w, 'tower_cycle', None)
    if tower is not None and getattr(tower, 'active', False):
        # 2026-12-09 20:0x 훈익: a Trial the user opened is adopted and run in 10-floor batches.
        # Never switch identity until it ends (energy shortage, floor 100, stop).
        return 'trial tower: %s %s' % (tower.task.get('mode'), tower.task.get('current_floor'))
    activity = getattr(w, 'activity', None)
    if activity is not None and getattr(activity, 'active', False):
        return 'activity: ' + str(activity.task.get('goal'))
    if getattr(w.arena_cycle, 'phase', '') or getattr(w.arena_cycle, 'request', None):
        return 'arena'
    # 2026-12-10 14:1x 훈익 (user "훈익이 중지하고 희옥으로들어가서 월드아레나 돌려줘"): the automatic first-dungeon
    # entry ('initial' ticket, idle recovery -- not a user request) could not find 훈익's portal and was re-armed every
    # 30 s, so the switch waited forever on 'remote request'. It no longer holds the switch; start() drops it.
    ticket = getattr(w, 'remote_ticket', None)
    initial = bool(ticket and ticket.get('initial'))
    if ticket and not initial:
        return 'remote request'
    if w.state not in (USER_SWITCH_STATES if user else SWITCH_STATES) or getattr(w, 'streak', 0) < 2:
        return 'not in the village or a dungeon repeat (' + str(w.state) + ')'
    if not initial and getattr(w, 'expected', None) not in (None, {'running'}, {'finished_no_sale'}):
        return 'waiting for ' + str(sorted(w.expected))
    return None


def next_key(account, now_key, manager=None):
    keys = order(account)
    rest = keys[keys.index(now_key) + 1:] + keys[:keys.index(now_key)] if now_key in keys else keys
    if manager is not None:
        for key in rest:
            if wa_pending(manager, account, key):
                return key, 'world arena due'
    return (rest[0] if rest else None), 'rotation'


# ------------------------------------------------------------------------------------------------ rotation
class Rotation:
    def __init__(self, manager):
        self.manager = manager
        self.data_dir = manager.cfg['data_dir']
        self.lock = threading.Lock()

    def workers(self):
        return [w for w in self.manager.workers if settings(getattr(w, 'account', None)) and
                (w.account.get('identities') or {})]

    def on_start(self):
        """Record which game account each rotated slot runs now; arm the game-start routine after a switch."""
        st = load(self.data_dir)
        now = time.time()
        for w in self.workers():
            key = current_key(w.account)
            row = st.setdefault(w.id, {})
            if row.get('current') != key:
                row.update(current=key, since=now)
            row.setdefault('since', now)
            if row.pop('arm_routine', None) == key:
                row['arm_on_village'] = key
            if row.pop('wa_after_switch', None) == key:
                row['wa_on_village'] = key
            LOG.info('%s identity rotation on: now %s since %s, order %s, every %s min', w.id, key,
                     time.strftime('%H:%M', time.localtime(row['since'])), order(w.account),
                     settings(w.account).get('minutes', DEFAULT_MINUTES))
        save(self.data_dir, st)

    def tick(self):
        with STATE_LOCK:
            self._tick()

    def _tick(self):
        st = load(self.data_dir)
        for w in self.workers():
            row = st.setdefault(w.id, {})
            if row.get('wa_on_village') and self.start_world_arena(w, row):
                row.pop('wa_on_village', None)
            elif row.get('arm_on_village') and not row.get('wa_on_village') and self.arm_routine(w):
                row.pop('arm_on_village', None)
            elif not row.get('wa_on_village') and self.routine_due(w):
                self.arm_routine(w)
            why = self.decide(w, row)
            if why:
                key, reason = why
                row.update(last_try=time.time(), trying=key, reason=reason)
                save(self.data_dir, st)
                self.start(w, key, reason)
        save(self.data_dir, st)      # also keeps hold_logged (the 'held' line every 15 min, not every minute)

    def start_world_arena(self, w, row):
        """Design 42: World Arena 30 asked with the switch, once the new account's village is seen."""
        if row.get('wa_on_village') != current_key(w.account):
            return True
        if w.state != 'dungeon_home' or getattr(w, 'streak', 0) < 2 or w.paused.is_set():
            return False
        from .world_arena_controls import start_worker
        name = target_of(w.account, current_key(w.account))[0]
        try:
            _, message = start_worker(self.manager, w)
            LOG.info('%s identity switch: World Arena for %s started: %s', w.id, name, message)
        except ValueError as exc:
            LOG.warning('%s identity switch: World Arena for %s not started: %s', w.id, name, exc)
        return True

    def arm_routine(self, w):
        """Once per game account per day, the first time its village is seen after a switch."""
        from . import morning_routine
        from .daily_startup import load_settings
        if w.state != 'dungeon_home' or getattr(w, 'streak', 0) < 2 or w.paused.is_set():
            return False
        if not load_settings(self.manager.cfg).get('morning_routine'):
            return True
        day = today()
        if morning_routine.task(w).get('day') == day:
            LOG.info('%s identity rotation: game start routine already ran today for %s', w.id, current_key(w.account))
            return True
        morning_routine.arm(w, day, 'rotation-%d' % time.time())
        return True

    def routine_due(self, w):
        """2026-12-17 (user "일일미션 월드아레나 아레나 월드보스 에너지받기 상점갱신후 구매 등등 다 제대로 관리하고있니?"): the
        game-start routine was armed only after a switch this rotation made. 칸다소바 came in at 09:04 by another way
        (game_identity_switch) and 희옥's 08:30 start was login-only, so neither ran it today: mailbox (energy gifts) last
        12-16 08:00 / 13:00, exploration left unread since 12-13 / 12-16. Whoever is in the slot runs it once a day,
        after its World Arena daily start (that one comes first, as after a 'world arena due' switch)."""
        from . import morning_routine
        from .daily_startup import load_settings
        try:
            if not load_settings(self.manager.cfg).get('morning_routine'):
                return False
        except (OSError, ValueError, KeyError):
            return False
        if morning_routine.task(w).get('day') == today() or morning_routine.active(w):
            return False
        world = getattr(w, 'world_cycle', None)
        if world is not None and (world.active or (world.task or {}).get('start_requested')):
            return False
        return not wa_pending(self.manager, w.account, current_key(w.account))

    def decide(self, w, row, now=None):
        """(target key, reason) when a switch should start now."""
        cfg = settings(w.account)
        if not cfg or w.id in RUNNING:
            return None
        now = time.time() if now is None else now
        req = row.get('user_request')
        if req and now - req.get('at', 0) > USER_TTL:
            LOG.warning('%s identity switch request to %s expired (%d h)', w.id, req.get('to'), USER_TTL // 3600)
            row.pop('user_request', None)
            req = None
        if req:
            key = current_key(w.account)
            if req.get('to') == key:
                row.pop('user_request', None)
                return None
            if now - row.get('last_fail', 0) < USER_RETRY:
                return None
            blocked = busy(self.manager, w, user=True)
            self.note_hold(w, row, blocked, now, 'user request')
            if blocked:
                return None
            return req['to'], 'user request'
        day = today()
        if row.get('fail_day') == day and row.get('fails', 0) >= DAILY_FAIL_LIMIT:
            return None
        if now - row.get('last_fail', 0) < FAIL_BACKOFF:
            return None
        key = current_key(w.account)
        target, reason = next_key(w.account, key, self.manager)
        if not target or target == key:
            return None
        dwell = now - row.get('since', now)
        limit = float(cfg.get('minutes', DEFAULT_MINUTES)) * 60
        if reason == 'world arena due':
            if dwell < MIN_DWELL:
                return None
        elif dwell < limit:
            return None
        blocked = busy(self.manager, w)
        self.note_hold(w, row, blocked, now, reason)
        if blocked:
            if now - row.get('hold_logged', 0) > 900:
                row['hold_logged'] = now
                LOG.info('%s identity rotation due (%s -> %s, %d min) but held: %s', w.id, key, target,
                         dwell // 60, blocked)
            return None
        return target, reason

    @staticmethod
    def note_hold(w, row, blocked, now, reason):
        """Design 42: how long a due switch has waited for the same reason (read by stuck_watch)."""
        if not blocked:
            row.pop('held', None)
            return
        held = row.get('held') or {}
        if held.get('why') != blocked or held.get('for') != reason:
            row['held'] = {'why': blocked, 'for': reason, 'since': now}
        if reason == 'user request' and now - row.get('user_hold_logged', 0) > 300:
            row['user_hold_logged'] = now
            LOG.info('%s identity switch requested by the user, waiting: %s', w.id, blocked)

    def start(self, w, key, reason):
        with LOCK:
            if w.id in RUNNING:
                return
            RUNNING.add(w.id)
        daily = getattr(self.manager, 'daily_startup', None)
        if daily is not None:
            with daily.lock:
                daily.busy.add(w.id)
        w.boot_preparing = True
        w.boot_login_only = False
        with w.control:
            ticket = getattr(w, 'remote_ticket', None)
            if ticket and ticket.get('initial'):
                LOG.info('%s identity switch drops the automatic dungeon entry (%s)', w.id, ticket.get('action'))
                w.remote_ticket = None
                w.expected = None
        threading.Thread(target=self._job, args=(w, key, reason), daemon=True, name='identity-switch-' + w.id).start()

    def _job(self, w, key, reason):
        from .game_identity import learn_name, learnable, name_templates, read_name, request_restart, select
        from .mumu_launcher import LaunchError
        from .startup_login import run as login
        manager = self.manager
        daily = getattr(manager, 'daily_startup', None)
        stop = getattr(daily, 'stop', None) or w.stop
        current = current_key(w.account)
        target = target_of(w.account, key)
        ok = False
        detail = ''
        try:
            LOG.info('%s identity switch %s -> %s (%s, %s) start: %s', w.id, current, key, target[0], target[1], reason)
            templates = name_templates(w.cfg, w.account)

            def allowed():
                return not (manager.emergency.is_set() or w.stop.is_set() or stop.is_set()
                            or w.store.flag(w.id, 'manual_pause'))

            def progress(phase, detail):
                LOG.info('%s identity switch step: %s', w.id, w.history[-1][1] if w.history else detail)
            login(w, manager.cfg, allowed, progress, stop, timeout=SWITCH_TIMEOUT,
                  extra=reader(w, target, current, templates), extra_actions=ACTIONS,
                  run_id='identity-' + time.strftime('%Y%m%d-%H%M%S'),
                  changed_gap=CHANGED_GAP, poll=POLL_SECONDS)
            image = w.last_image
            seen, score, _ = read_name(image, templates) if image is not None else (None, 0.0, 0.0)
            if seen is None:
                # 12-10: the target was chosen by its Hive ID; a renamed target without a name picture is learned.
                learn_key, crop = learnable(w.account, templates, image, score)
                if learn_key == key:
                    learn_name(w.cfg, w.account, key, crop)
                    seen = key
            if seen != key:
                raise LaunchError('전환 뒤 마을 닉네임이 %s (%.2f) · 목표 %s' % (seen, score, key))
            ok = True
        except LaunchError as exc:
            detail = str(exc)
        except Exception as exc:
            LOG.exception('%s identity switch failed', w.id)
            detail = 'error ' + type(exc).__name__
        finally:
            w.boot_preparing = False
            if daily is not None:
                with daily.lock:
                    daily.busy.discard(w.id)
        with STATE_LOCK:
            self._finish(w, key, reason, current, target, ok, detail)

    def _finish(self, w, key, reason, current, target, ok, detail):
        from .game_identity import request_restart, select
        manager = self.manager
        st = load(self.data_dir)
        row = st.setdefault(w.id, {})
        row.pop('trying', None)
        req = row.get('user_request') or {}
        if not ok and req.get('to') == key and detail != '관리자 종료':
            req['fails'] = req.get('fails', 0) + 1
            row['last_fail'] = time.time()
            if req['fails'] >= USER_FAIL_LIMIT:
                row.pop('user_request', None)
                notify(manager, '%s: %s 전환 요청 실패 %d번 · 요청을 지웠습니다 (%s)' % (
                    getattr(w, 'name', w.id), target[0], req['fails'], detail))
            save(self.data_dir, st)
            with LOCK:
                RUNNING.discard(w.id)
            LOG.warning('%s identity switch %s -> %s (user request) failed: %s (%d/%d)', w.id, current, key, detail,
                        req['fails'], USER_FAIL_LIMIT)
            return
        if not ok and detail == '관리자 종료':
            # 2026-12-10 14:49: a manager restart cut the switch; that is not a failed switch (no 30 min back-off).
            save(self.data_dir, st)
            with LOCK:
                RUNNING.discard(w.id)
            LOG.info('%s identity switch %s -> %s interrupted by the manager stopping; not counted', w.id, current, key)
            return
        if not ok:
            day = today()
            if row.get('fail_day') != day:
                row.update(fail_day=day, fails=0)
            row.update(fails=row.get('fails', 0) + 1, last_fail=time.time(), last_error=detail)
            save(self.data_dir, st)
            with LOCK:
                RUNNING.discard(w.id)
            LOG.warning('%s identity switch %s -> %s failed: %s (retry in %d min, %d/%d today)', w.id, current, key,
                        detail, FAIL_BACKOFF // 60, row['fails'], DAILY_FAIL_LIMIT)
            return
        # The game now runs the target account: stop acting with the old records, rewrite, restart.
        w.pause('identity_rotation')
        select(self.data_dir, w.id, key)
        row.update(arm_routine=key, switched_at=time.time(), last_switch=f'{current}->{key}')
        if req.get('to') == key:
            row.pop('user_request', None)
            if req.get('wa'):
                row['wa_after_switch'] = key
        hist = (row.get('history') or [])[-30:]
        hist.append({'at': time.time(), 'from': current, 'to': key, 'reason': reason})
        row['history'] = hist
        save(self.data_dir, st)
        log_path = Path(self.data_dir) / 'game-identity-switches.json'
        try:
            history = json.loads(log_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            history = []
        history = (history + [{'account': w.id, 'from': current, 'to': key, 'at': time.time(), 'by': 'rotation'}])[-50:]
        log_path.write_text(json.dumps(history, ensure_ascii=False), encoding='utf-8')
        LOG.warning('%s identity switch %s -> %s done in the game; restarting the manager with %s records',
                    w.id, current, key, target[0])
        request_restart(manager, f'{w.id} rotation {current}->{key}')


def loop(rotation):
    time.sleep(120)   # workers reach a recognised screen after a (re)start
    rotation.on_start()
    while True:
        try:
            rotation.tick()
        except Exception:
            LOG.exception('identity rotation pass failed')
        time.sleep(CHECK_SECONDS)


def start(manager):
    rotation = Rotation(manager)
    if not rotation.workers():
        return None
    manager.identity_rotation = rotation
    threading.Thread(target=loop, args=(rotation,), daemon=True, name='identity-rotation').start()
    return rotation


# ------------------------------------------------------------------------------------------------ user requests
def key_by_name(account, name):
    """'훈익' / 'hunik' / '희옥' / 'default' -> identity key of this slot, else None."""
    want = _norm(name)
    for key in order(account):
        # 12-10: 'aliases' keep the old nickname usable after a rename (훈익 -> 칸다소바).
        aliases = (account.get('default_aliases') if key == 'default' else
                   ((account.get('identities') or {}).get(key) or {}).get('aliases')) or []
        if want in (_norm(key), _norm(target_of(account, key)[0]), *map(_norm, aliases)):
            return key
    return None


def request_user(manager, worker, key, world_arena=False):
    """Design 42: the user asks for one game account of a rotated slot now (Kakao '3번 훈익 전환' /
    '3번 희옥 월드아레나', dashboard, local queue 'identity:KEY[:wa]'). Returns the reply text."""
    from . import morning_routine
    account = getattr(worker, 'account', None) or {}
    if not settings(account) or not account.get('identities'):
        raise ValueError(getattr(worker, 'name', worker.id) + ': 계정 교대 대상이 아닙니다.')
    if key not in order(account):
        raise ValueError('전환할 계정을 찾지 못했습니다: ' + str(key))
    name = target_of(account, key)[0] or key
    label = getattr(worker, 'name', worker.id)
    current = current_key(account)
    if key == current:
        if not world_arena:
            return '%s: 이미 %s 계정입니다.' % (label, name)
        from .world_arena_controls import start_worker
        _, message = start_worker(manager, worker)
        return '%s: 이미 %s 계정 · %s' % (label, name, message)
    data_dir = manager.cfg['data_dir']
    with STATE_LOCK:
        st = load(data_dir)
        row = st.setdefault(worker.id, {})
        row['user_request'] = {'to': key, 'wa': bool(world_arena), 'at': time.time()}
        row.pop('last_fail', None)
        row.pop('held', None)
        save(data_dir, st)
    notes = []
    world = getattr(worker, 'world_cycle', None)
    if world is not None and (world.active or (world.task or {}).get('start_requested')):
        with worker.control:
            world.stop_validation()
        notes.append('지금 월드아레나는 진행 중인 판까지만')
    if morning_routine.active(worker):
        t = morning_routine.task(worker)
        morning_routine.advance(worker, t, 'done', '사용자 전환 요청(%s)으로 접속 순서 종료' % name)
        notes.append('진행 중이던 접속 순서 종료')
    with worker.control:
        ticket = getattr(worker, 'remote_ticket', None)
        if ticket and ticket.get('initial'):
            worker.remote_ticket = None
            worker.expected = None
    blocked = busy(manager, worker, user=True)
    LOG.warning('%s identity switch requested by the user: %s -> %s%s (now: %s)', worker.id, current, key,
                ' then World Arena' if world_arena else '', blocked or 'free')
    text = '%s: %s 전환%s 요청 접수' % (label, name, ' 후 월드아레나 30판' if world_arena else '')
    if notes:
        text += ' · ' + ' · '.join(notes)
    text += (' · 기다리는 중: ' + blocked) if blocked else ' · 1분 안에 전환 시작'
    return text


def notify(manager, text):
    """Kakao progress report (same channel as the stall recovery)."""
    try:
        data = {'kind': 'progress_report', 'text': '[서머너즈워 계정 교대]\n' + text}
        eid = manager.store.event('identity_rotation', data)
        manager.notifier.submit(eid, 'identity_rotation', data)
    except Exception:
        LOG.exception('identity rotation notification failed')
