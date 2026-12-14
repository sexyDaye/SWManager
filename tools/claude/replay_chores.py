"""Replay study yields the account for exploration and World Boss (2026-12-04 20:0x, all accounts).

User 2026-12-04: "탐색은 무조건이라고 생각하면 돼" (14:0x) and "월보는 2시간에한번 … 월드아레나 진행중일땐 안해도 되지만
다른건 해야지" (13:3x). A replay study run (tools/claude/replay_study_run.py, target up to 1000 matches) pauses the
manager for hours; 옥절 13:39~20:02 kept a finished exploration and World Boss 0/3. The run asks ``due()`` every
20 s; when something is due it leaves between matches, resumes the manager until ``done()`` (or a time limit) and
then pauses it again and records on. Read-only: only ledger flags and manager-config.json are read here.
"""
import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
KST = ZoneInfo('Asia/Seoul')
COOLDOWN = 60 * 60          # the same reason yields at most once an hour
MIN_WAIT = 120              # the manager needs a moment at the village before anything can be judged
MAX_WAIT = 40 * 60
BOSS_CHECK_SECONDS = 7200   # swmanager.world_boss.WorldBoss.CHECK_SECONDS


def kst_day(wall=None):
    return datetime.fromtimestamp(time.time() if wall is None else wall, KST).date().isoformat()


def flags(account, db_path=None):
    db = sqlite3.connect(str(db_path or ROOT / 'data-runtime/ledger.sqlite3'), timeout=10)
    try:
        rows = db.execute('select name,value from account_flags where account=?', (account,)).fetchall()
    finally:
        db.close()
    out = {}
    for name, value in rows:
        try:
            out[name] = json.loads(value)
        except (TypeError, ValueError):
            out[name] = value
    return out


def config(path=None):
    try:
        return json.loads(Path(path or ROOT / 'manager-config.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        return {}


def account_cfg(cfg, account):
    return next((a for a in cfg.get('accounts', []) if a.get('id') == account), {})


def exploration_due(f, cfg, account, now):
    if cfg.get('exploration_enabled') is False:
        return None
    if (account_cfg(cfg, account).get('exploration') or {}).get('target') not in {'chaos5', 'kairos_dragon8'}:
        return None
    t = f.get('exploration_timer') or {}
    if not isinstance(t, dict) or not t:
        return '탐색 상태 모름'
    if t.get('complete'):
        return '탐색 끝남'
    if not t.get('running'):
        return '탐색 안 돎'
    left = t.get('remaining')
    if type(left) in (int, float):
        if not t.get('repeat'):
            left -= max(0.0, now - float(t.get('flow_at') or now))   # the manager's countdown since its last save
        if left <= 0:
            return '탐색 끝남(남은 시간 0)'
    return None


def boss_due(f, cfg, account, now):
    a = account_cfg(cfg, account)
    if cfg.get('mode') != 'live' or a.get('observation_only') or a.get('activity_mode') == 'world_arena_only':
        return None
    if f.get('world_boss_auto') is not True:
        return None
    daily = f.get('world_boss_daily') or {}
    played = int(daily.get('played') or 0) if isinstance(daily, dict) and daily.get('day') == kst_day(now) else 0
    if played >= 3:
        return None
    info = f.get('world_boss_available_at') or {}
    if isinstance(info, dict) and type(info.get('at')) in (int, float) and info['at'] > now:
        return None
    if now - float(f.get('world_boss_check_at') or 0) < BOSS_CHECK_SECONDS:
        return None
    return '월드보스 %d/3' % played


def due(account, last=None, now=None, *, db_path=None, cfg_path=None):
    """[(key, text), ...] of things the manager should do now; ``last`` = {key: time of the last yield}."""
    now = time.time() if now is None else now
    f, cfg, last = flags(account, db_path), config(cfg_path), last or {}
    out = []
    for key, check in (('exploration', exploration_due), ('world_boss', boss_due)):
        text = check(f, cfg, account, now)
        if text and now - float(last.get(key) or 0) >= COOLDOWN:
            out.append((key, text))
    return out


def done(account, keys, since, now=None, *, db_path=None, cfg_path=None):
    """True when every yielded job was handled (or tried) by the manager after ``since``, or the time is up."""
    now = time.time() if now is None else now
    if now - since < MIN_WAIT:
        return False
    if now - since >= MAX_WAIT:
        return True
    f, cfg = flags(account, db_path), config(cfg_path)
    for key in keys:
        if key == 'exploration':
            t = f.get('exploration_timer') or {}
            task = f.get('exploration_task') or {}
            if not isinstance(task, dict) or task.get('enabled'):
                return False                         # the exploration window is still being handled
            started = (isinstance(t, dict) and t.get('running') and not t.get('complete')
                       and float(t.get('read_at') or 0) > since and exploration_due(f, cfg, account, now) is None)
            tried = float(task.get('finished') or 0) > since
            if not (started or tried):
                return False
        elif key == 'world_boss':
            task = f.get('world_boss_task') or {}
            if not isinstance(task, dict) or task.get('enabled'):
                return False                         # a World Boss run is going: never pause it half way
            check = float(f.get('world_boss_check_at') or 0)
            if check > since:
                # The manager started one during this yield: wait for that run to end (its entry may take a while).
                if not (float(task.get('started') or 0) >= check - 5 and float(task.get('finished') or 0) > check):
                    return False
            elif boss_due(f, cfg, account, now) is not None:
                return False
    return True
