"""Which game account is logged in on an emulator slot (design 36).

User 2026-12-09: slot 3 (희옥) is used for another game account (훈익). 희옥 will come back, so nothing of hers may
change. The slot id (account3) stays: MuMu binding, window, vision and the sale/purchase safety are the emulator's.
What belongs to the game account - state flags, World Arena results, World Arena roster profile, dungeon choice -
is kept per identity.

- manager-config.json account entry: ``"identities": {"<key>": {overrides...}}``
- data-runtime/game-identity.json: ``{"account3": "<key>"}``; missing/empty = the account's own (default) identity.
- Applied when the manager starts (load_config). A switch needs a restart.
"""
import json
from pathlib import Path

FILE = 'game-identity.json'
# Overrides that are not account-entry keys.
META = {'initial_flags', 'aliases'}
# Slot-wide flags: a user stop and the crystal safety stop hold whoever is logged in.
SLOT_FLAGS = frozenset({'manual_pause', 'crystal_blocked'})


def path(data_dir):
    return Path(data_dir) / FILE


def selected(data_dir):
    try:
        value = json.loads(path(data_dir).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict):
        raise ValueError('game_identity_file_invalid')
    return {k: v for k, v in value.items() if isinstance(v, str) and v}


def apply(cfg):
    """Overlay the selected identity on each account entry. cfg['data_dir'] must already be resolved."""
    chosen = selected(cfg['data_dir'])
    for a in cfg.get('accounts', []):
        key = chosen.get(a.get('id'))
        if not key:
            continue
        table = a.get('identities') or {}
        if key not in table:
            raise ValueError(f"game_identity_unknown: {a.get('id')} {key}")
        override = table[key]
        a['default_summoner_name'] = a.get('summoner_name')
        a['default_hive_id'] = a.get('hive_id')   # design 40: the rotation switches back by Hive ID
        a.update({k: v for k, v in override.items() if k not in META})
        if 'world_arena_profile' not in override:
            # Never draft with the other game account's roster: no profile = World Arena engine not attached.
            a['world_arena_profile'] = None
        a['identity'] = key
        a['identity_initial_flags'] = dict(override.get('initial_flags') or {})
    return cfg


def scopes(accounts):
    return {a['id']: a['identity'] for a in accounts if a.get('identity')}


def scoped(account, name, table):
    key = table.get(account)
    return account + '#' + key if key and name not in SLOT_FLAGS else account


def journal_path(data_dir, account_cfg):
    key = (account_cfg or {}).get('identity')
    base = Path(data_dir)
    if not key:
        return base / 'world-arena.sqlite3'
    folder = base / ('identity-' + key)
    folder.mkdir(parents=True, exist_ok=True)
    return folder / 'world-arena.sqlite3'


def seed(store, account_cfg):
    """initial_flags fill an identity's empty flags once (e.g. 훈익's dungeon = 거인의 던전)."""
    for name, value in (account_cfg.get('identity_initial_flags') or {}).items():
        if store.flag(account_cfg['id'], name) is None:
            store.flag(account_cfg['id'], name, value)


# ----------------------------------------------------------------------------------------------------------------
# Nickname watch (user 2026-12-09 14:1x: "훈익이하다가 언제든 희옥으로 넘어갈수도있음 / 3번은 그럼 닉네임 인식해서 돌리게")
#
# The village shows the logged-in nickname under 'LV100 MAX' (top left). For an account entry with `identities`,
# a verified village frame is compared with the name pictures profiles/templates/identity/<id>-<key>.png
# ('default' = the entry's own account). Two agreeing reads naming another configured game account switch the
# slot: the worker stops acting, game-identity.json is rewritten, and the manager restarts itself once no account
# is inside a World Arena match (RESTART_HOLD holds new matchmaking meanwhile). Unknown names only log.
import logging
import threading
import time as _time

LOG = logging.getLogger('swmanager')
CHECK_SECONDS = 20
CONFIRM = 2
MIN_SCORE = 0.80
MIN_MARGIN = 0.10
SEARCH = (240, 80, 540, 190)     # 1920x1080 frame
SWITCH_COOLDOWN = 600            # a second automatic switch this soon means a misread: pause instead
RESTART_WAIT = 1200
RECONFIRM_GAP = 120         # no tick this long (pause, login helper, switch job) -> confirm the name again
UNREAD_LIMIT = 5
UNCONFIRMED_SECONDS = 3


def template_dir(cfg):
    return Path(cfg.get('_config_path', 'manager-config.json')).resolve().parent / 'profiles' / 'templates' / 'identity'


def name_templates(cfg, account_cfg):
    import cv2
    import numpy as np
    from PIL import Image
    out = {}
    for key in ['default', *sorted(account_cfg.get('identities') or {})]:
        p = template_dir(cfg) / f"{account_cfg['id']}-{key}.png"
        if p.is_file():
            out[key] = cv2.cvtColor(np.asarray(Image.open(p).convert('RGB')), cv2.COLOR_RGB2GRAY)
    return out


def read_name(image, templates):
    """(key or None, best score, margin) for a 1920x1080-scaled village frame."""
    import cv2
    import numpy as np
    if not templates:
        return None, 0.0, 0.0
    im = image.convert('RGB')
    if im.size != (1920, 1080):
        im = im.resize((1920, 1080))
    area = cv2.cvtColor(np.asarray(im.crop(SEARCH)), cv2.COLOR_RGB2GRAY)
    scores = sorted(((float(cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))[1]), k)
                     for k, t in templates.items()), reverse=True)
    best, key = scores[0]
    margin = best - (scores[1][0] if len(scores) > 1 else 0.0)
    if best < MIN_SCORE or margin < MIN_MARGIN:
        return None, best, margin
    return key, best, margin


# 2026-12-10 22:1x (user: "훈익 << 계정 닉네임을 칸다소바로 바꿨어"): a renamed game account read as 'unknown name'
# (21:55 best 0.41) and village actions went on after 5 unreadable reads. A slot holds exactly the game accounts of
# its entry (Hive accounts saved in the emulator), so when ONE of them has no name picture and a verified village
# shows the name plate with none of the known names, that plate is the missing account: its picture is learned
# (watch: two equal reads; identity switch: the Hive-ID-verified target, one read). Delete a stale picture to relearn.
LEARN_BOX = (250, 104, 500, 162)          # name line of the plate (wide enough for 4+ characters), 1920x1080
LEARN_MAX_SCORE = 0.6                     # every known name clearly absent
LEARN_SAME = 0.95                         # two watch reads of the new plate agree
LEARN_MIN_STD = 20.0                      # the crop holds text, not an empty plate
LEARN_TRIES = 10                          # reads that never agree fall back to the unreadable-name path


def _frame(image):
    import numpy as np
    im = image.convert('RGB')
    if im.size != (1920, 1080):
        im = im.resize((1920, 1080))
    return np.asarray(im, dtype=np.int16)


def plate_visible(image):
    """The village name plate is in view and not dimmed: tan line above the name, brown edge below it."""
    import numpy as np
    a = _frame(image)
    top = (np.abs(a[100, 250:500] - (212, 184, 121)).max(1) < 30).mean()
    edge = (np.abs(a[165, 250:500] - (153, 113, 53)).max(1) < 25).mean()
    return bool(top >= 0.9 and edge >= 0.9)


def name_crop(image):
    import cv2
    import numpy as np
    x0, y0, x1, y1 = LEARN_BOX
    return cv2.cvtColor(_frame(image)[y0:y1, x0:x1].astype(np.uint8), cv2.COLOR_RGB2GRAY)


def missing_key(account_cfg, templates):
    """The single game account of this slot without a name picture, else None."""
    missing = [k for k in ['default', *sorted(account_cfg.get('identities') or {})] if k not in templates]
    return missing[0] if len(missing) == 1 else None


def learn_name(cfg, account_cfg, key, crop):
    from PIL import Image
    p = template_dir(cfg) / f"{account_cfg['id']}-{key}.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(crop).save(p)
    LOG.warning('%s learned the village name picture of %s from the game (%s)', account_cfg['id'], key, p.name)
    return p


def learnable(account_cfg, templates, image, score):
    """(missing key, crop) when this village frame shows the name plate of the slot's account without a picture."""
    key = missing_key(account_cfg, templates)
    if key is None or score >= LEARN_MAX_SCORE or image is None or not plate_visible(image):
        return None, None
    crop = name_crop(image)
    if float(crop.std()) < LEARN_MIN_STD:
        return None, None
    return key, crop


def select(data_dir, account, key):
    chosen = selected(data_dir)
    if key in (None, '', 'default'):
        chosen.pop(account, None)
    else:
        chosen[account] = key
    path(data_dir).write_text(json.dumps(chosen, ensure_ascii=False), encoding='utf-8')


def _switch_log(data_dir):
    p = Path(data_dir) / 'game-identity-switches.json'
    try:
        return p, json.loads(p.read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return p, []


def watch(w, o, now):
    """True when this tick stopped the worker for a game-account switch."""
    acc = getattr(w, 'account', None) or {}
    if not acc.get('identities'):
        return False
    st = w.__dict__.setdefault('_identity_watch', {'next': 0.0, 'key': None, 'count': 0, 'warned': 0.0,
                                                   'confirmed': False, 'unread': 0, 'last_tick': 0.0})
    # 2026-12-09 18:0x (design 40): after a manual in-game switch to 희옥 the worker still held 훈익's records and,
    # in the ~40 s before two nickname reads, started 훈익's red-energy region (karzhan) on 희옥's game. Village
    # actions now wait until the name plate confirms the current records: after a start, a pause (tick gap) or a
    # login screen (a game reload may bring another account).
    gap = now - st.get('last_tick', 0.0)
    st['last_tick'] = now
    if gap > RECONFIRM_GAP or str(o.state).startswith(('startup', 'relogin')):
        if st.get('confirmed'):
            LOG.info('%s nickname to be confirmed again before village actions (%s)', w.id,
                     'login screen' if gap <= RECONFIRM_GAP else 'resumed after %ds' % gap)
        st.update(confirmed=False, unread=0)
    if o.state != 'dungeon_home':
        return False
    if getattr(w, 'streak', 0) < 2:
        # 2026-12-10 22:28 (user: "훈익에서 희옥으로 내가 바꿨는데도 못알아차리넹"): the first village frame after a
        # 22-min pause (user switched to 희옥 meanwhile) was not read yet (streak 1) but not held either, so the
        # battle facility -> arena drain started with 훈익's records and the name was never read. Hold until read.
        return not st.get('confirmed')
    if now < st['next']:
        return bool(st.get('key')) or not st.get('confirmed')
    # Unconfirmed: read again in a few seconds; another name keeps the 20 s spacing between its two reads.
    st['next'] = now + (CHECK_SECONDS if st.get('confirmed') or st.get('key') else UNCONFIRMED_SECONDS)
    image = getattr(w, 'last_image', None)
    if image is None:
        return False
    if 'templates' not in st:
        st['templates'] = name_templates(w.cfg, acc)
    key, score, margin = read_name(image, st['templates'])
    current = acc.get('identity') or 'default'
    if key is None:
        st.update(key=None, count=0)
        learn_key, crop = learnable(acc, st['templates'], image, score)
        st['learn_tries'] = st.get('learn_tries', 0) + (learn_key is not None)
        if learn_key is not None and st['learn_tries'] <= LEARN_TRIES:
            import cv2
            prev = st.get('learn')
            if prev is not None and prev.shape == crop.shape and float(
                    cv2.matchTemplate(prev, crop, cv2.TM_CCOEFF_NORMED)[0][0]) >= LEARN_SAME:
                learn_name(w.cfg, acc, learn_key, crop)
                st['templates'] = name_templates(w.cfg, acc)
                st.pop('learn', None)
                st['next'] = now          # read again at once with the new picture
            else:
                st['learn'] = crop
                st['next'] = now + UNCONFIRMED_SECONDS
            return True                   # no village action until the name is known
        st.pop('learn', None)
        if score < 0.6 and now - st['warned'] > 1800:
            st['warned'] = now
            LOG.warning('%s village nickname not one of %s (best %.2f); records stay %s', w.id,
                        sorted(st['templates']), score, current)
        if not st.get('confirmed'):
            st['unread'] = st.get('unread', 0) + 1
            if st['unread'] >= UNREAD_LIMIT:
                st['confirmed'] = True
                LOG.warning('%s nickname unreadable %d times; village actions continue with %s records',
                            w.id, st['unread'], current)
        return not st.get('confirmed')
    if key == current:
        if not st.get('confirmed'):
            LOG.info('%s village nickname confirms %s records (%.2f)', w.id, current, score)
        st.update(key=None, count=0, confirmed=True, unread=0)
        return False
    st['count'] = st['count'] + 1 if st['key'] == key else 1
    st['next'] = now + CHECK_SECONDS          # two reads of another name stay 20 s apart
    st['key'] = key
    LOG.info('%s village nickname reads %s (%.2f, margin %.2f) while records are %s [%d/%d]',
             w.id, key, score, margin, current, st['count'], CONFIRM)
    st['confirmed'] = False
    if st['count'] < CONFIRM or w.operation or w.store.unresolved(w.id):
        return True          # another account's name: no village action with these records
    data_dir = w.cfg['data_dir']
    log_path, history = _switch_log(data_dir)
    wall = _time.time()
    recent = [h for h in history if h.get('account') == w.id and wall - h.get('at', 0) < SWITCH_COOLDOWN]
    name = (acc.get('identities', {}).get(key, {}) or {}).get('summoner_name') if key != 'default' else (
        acc.get('default_summoner_name') or acc.get('summoner_name'))
    if recent:
        LOG.warning('%s nickname switch to %s within %ds of the last one; paused instead', w.id, key, SWITCH_COOLDOWN)
        w.pause('game_identity_loop')
        return True
    history = (history + [{'account': w.id, 'from': current, 'to': key, 'at': wall, 'score': round(score, 3)}])[-50:]
    log_path.write_text(json.dumps(history, ensure_ascii=False), encoding='utf-8')
    select(data_dir, w.id, key)
    LOG.warning('%s game account changed in the game: %s -> %s (%s); restarting the manager with its records',
                w.id, current, key, name)
    w.pause('game_identity_switch')
    manager = getattr(getattr(w, 'challenge', None), 'manager', None)
    if manager is not None:
        request_restart(manager, f'{w.id} {current}->{key}')
    return True


_restart_lock = threading.Lock()


def request_restart(manager, why):
    if getattr(manager, '_identity_restart', False):
        return
    with _restart_lock:
        if getattr(manager, '_identity_restart', False):
            return
        manager._identity_restart = True
    threading.Thread(target=_restart_when_idle, args=(manager, why), daemon=True, name='identity-restart').start()


def _busy(w):
    if w.operation or w.store.unresolved(w.id):
        return True
    cycle = getattr(w, 'world_cycle', None)
    if cycle is None or getattr(cycle, 'runtime', None) is None:
        return False
    stage = (getattr(cycle, 'last_facts', None) or {}).get('stage')
    return (not cycle.nothing_in_flight()) or (cycle.active and stage not in (None, 'lobby'))


def _restart_when_idle(manager, why):
    hold = Path(manager.cfg['data_dir']) / 'RESTART_HOLD'
    hold.write_text('game identity switch ' + why, encoding='utf-8')   # new World Arena matches wait; removed at start-up
    start = _time.time()
    while _time.time() - start < RESTART_WAIT:
        busy = [w.id for w in manager.workers if _busy(w)]
        if not busy:
            break
        _time.sleep(5)
    else:
        LOG.warning('game identity restart: still busy after %ds (%s); restarting anyway', RESTART_WAIT, busy)
    relaunch(manager.cfg)


def relaunch(cfg):
    """Start the detached relauncher, then close our own dashboard window (same as a user closing it)."""
    import ctypes
    import os
    import subprocess
    import sys
    root = Path(cfg.get('_config_path', 'manager-config.json')).resolve().parent
    exe = root / '.venv' / 'Scripts' / 'pythonw.exe'
    args = [str(exe if exe.is_file() else sys.executable), '-X', 'utf8', str(root / 'tools' / 'relaunch_manager.py'),
            '--pid', str(os.getpid())]
    flags = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(args, cwd=str(root), creationflags=flags | 0x01000000, close_fds=True)   # + BREAKAWAY_FROM_JOB
    except OSError:
        subprocess.Popen(args, cwd=str(root), creationflags=flags, close_fds=True)
    LOG.warning('game identity: manager restarting (relauncher started)')
    if not close_own_dashboard():
        LOG.error('game identity: dashboard window not found; restart the manager by hand')


def close_own_dashboard(prefix='Summoners'):
    import ctypes
    import os
    user32 = ctypes.windll.user32
    found = []
    proc = os.getpid()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(hwnd, _):
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == proc and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value.startswith(prefix):
                found.append(hwnd)
        return True
    user32.EnumWindows(each, 0)
    for hwnd in found:
        user32.PostMessageW(hwnd, 0x0010, 0, 0)   # WM_CLOSE
    return bool(found)
