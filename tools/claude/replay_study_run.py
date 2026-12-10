"""Replay study run for one account (2026-11-29 22:50, user: 카톡이랑 관리자에서 리플레이 수집하는 기능).

Started by swmanager/replay_study.py (Kakao '1번 리플레이 수집' / '전체 리플레이 수집', dashboard button).
 1. queue 'pause' for the account (the manager finishes its work, returns to the village and pauses)
 2. wait until the ledger flag manual_pause is set (max 6 min)
 3. village -> 전투 -> arena cards -> 월드 아레나 -> (notice 확인) -> 관전 -> 리플레이 -> 등급별 + 심판자 3,
    every screen checked by template (tools/claude/replay_tpl/*.png), up to 3 attempts
 4. run tools/claude/replay_watch.py N <account> (records every match; auto analysis every 100, replay_learn.py)
 5. on finish, stop file (data-runtime/REPLAY_STOP-<account>) or failure: back to the list, close the window,
    back to the village, queue 'resume'.
State for the menu/dashboard: data-runtime/replay-study-<account>.json {state, started, recorded, detail, pid}.
No purchase, no crystal, no battle input (replays only).
Usage: .venv/Scripts/python.exe -X utf8 -u tools/claude/replay_study_run.py account2 [N=300]
"""
import io
import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
ACCOUNT = sys.argv[1]
N = int(sys.argv[2]) if len(sys.argv) > 2 else 300
# 2026-12-02 17:10 user: '빨3 2 1 의 데이터 기준으로' — list grade per run (dropdown grid at 1920 px: rows bronze..red,
# columns 1-3 stars; red row y 806, teal row y 704). Stars-only templates: 1.0 on their grade, <= 0.873 on the others.
TIER = sys.argv[3] if len(sys.argv) > 3 else 'red3'
TIER_TAP = {'red1': (934, 806), 'red2': (1154, 806), 'red3': (1374, 806), 'teal3': (1372, 704)}
SERIAL = {'account1': '127.0.0.1:16512', 'account2': '127.0.0.1:16544', 'account3': '127.0.0.1:16480'}[ACCOUNT]
ADB = 'C:/Program Files/Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe'
PY = str(ROOT / '.venv/Scripts/python.exe')
STATE = ROOT / 'data-runtime' / ('replay-study-%s.json' % ACCOUNT)
STOP = ROOT / 'data-runtime' / ('REPLAY_STOP-%s' % ACCOUNT)
TPL = {k: np.asarray(Image.open(ROOT / 'tools/claude/replay_tpl' / (k + '.png')).convert('RGB'))
       for k in ('cards', 'lobby', 'notice_ok', 'filter_ok', 'replay_tab', 'filter_bar', 'filter_red1', 'filter_red2', 'filter_red3')}
# 2026-12-02 09:02 다에: the fixed 'village ground' tap hit a building (menu 마나/충전/정보/편집 hid 전투) and the
# recovery BACK key opened '게임을 종료하시겠습니까?'. 960-px templates (qa-native/replay-study-fail 12-02 frames):
# 전투 button, building menu, exit dialog — each 1.0 on its screen, <= 0.38 elsewhere.
TPL960 = {k: np.asarray(Image.open(ROOT / 'tools/claude/replay_tpl' / (k + '_960.png')).convert('RGB'))
          for k in ('battle_btn', 'building_menu', 'exit_dialog', 'guild_menu', 'guild_rival', 'repeat_menu', 'arena_window', 'pack_shop')}
# 2026-12-02 22:56: opening the battle map can raise the package shop popup (속성 소환서 패키지; the manager calls it
# dungeon_promotion and closes it). Left panel '상점 / ON OFF' + the X glyph: 0.98-1.0 on it, <= 0.64 elsewhere.
_PACK_X = np.asarray(Image.open(ROOT / 'tools/claude/replay_tpl/pack_close_960.png').convert('RGB'))


def close_pack(im):
    small = cv2.resize(im, (960, 540), interpolation=cv2.INTER_AREA)
    if (float(cv2.matchTemplate(small, TPL960['pack_shop'], cv2.TM_CCOEFF_NORMED).max()) > .9 and
            float(cv2.matchTemplate(np.ascontiguousarray(small[30:100, 890:960]), _PACK_X, cv2.TM_CCOEFF_NORMED).max()) > .9):
        tap(1868, 130, 2)                                                   # the popup's X only (never a buy button)
        return shot()
    return im
started = time.strftime('%Y-%m-%d %H:%M:%S')


def state(s, detail='', **extra):
    rec = {'account': ACCOUNT, 'state': s, 'detail': detail, 'started': started, 'updated': time.strftime('%Y-%m-%d %H:%M:%S'),
           'pid': os.getpid(), 'target': N, 'recorded': recorded(), **extra}
    STATE.write_text(json.dumps(rec, ensure_ascii=False), encoding='utf8')
    print(time.strftime('%H:%M:%S'), ACCOUNT, s, detail, flush=True)


def recorded():
    p = ROOT / 'data-runtime/replay-focus.jsonl'
    if not p.exists():
        return 0
    n = 0
    for l in p.read_text(encoding='utf8').splitlines():
        if ('"by": "%s"' % ACCOUNT) in l and '"layout_ok": true' in l and started[:10] in l:
            n += 1
    return n


def adb(*a):
    return subprocess.run([ADB, '-s', SERIAL, *a], capture_output=True)


def tap(x, y, wait=2.0):
    adb('shell', 'input', 'tap', str(x), str(y)); time.sleep(wait)


def shot():
    return np.asarray(Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p').stdout)).convert('RGB'))


def score(im, k):
    return float(cv2.matchTemplate(im, TPL[k], cv2.TM_CCOEFF_NORMED).max())


def queue(action):
    db = sqlite3.connect(ROOT / 'data-runtime/remote.sqlite3')
    db.execute('INSERT INTO commands VALUES(?,?,?,?,?,?,?)', (uuid.uuid4().hex[:12], 'local-replay-study', ACCOUNT, action,
                                                             time.time() + 300, 'queued', ''))
    db.commit(); db.close()


def paused():
    db = sqlite3.connect(ROOT / 'data-runtime/ledger.sqlite3')
    try:
        row = db.execute("select value from account_flags where account=? and name='manual_pause'", (ACCOUNT,)).fetchone()
    finally:
        db.close()
    if row and row[0] not in ('false', 'null', '0', '""'):
        return True
    # 2026-11-29 23:05: an account already auto-paused (e.g. activity_unknown_screen) never takes the new pause
    # command; its latest 'paused:' / 'resumed' line in runtime.log decides.
    with open(ROOT / 'data-runtime/runtime.log', 'rb') as fh:
        fh.seek(0, 2); fh.seek(max(0, fh.tell() - 600000))
        tail = fh.read().decode('utf8', 'replace').splitlines()
    from datetime import datetime
    paused_at = None
    # 2026-12-03 13:11 희옥: an auto-pause (12:33 'paused: unknown_screen_persisted') the manager recovered from by
    # itself at 12:36 ('normal screen verified; recovering from …', no resume command) still counted as paused, so the
    # study navigated while the manager was stopping a dungeon run (13:11:42-13:12:11, two drivers on one account).
    # An action or a recovery of this account logged after its latest pause line means the manager is running.
    for line in reversed(tail):
        if (ACCOUNT + ' action=') in line or (ACCOUNT + ' normal screen verified; recovering') in line:
            return False
        if (ACCOUNT + ' paused:') in line or (ACCOUNT + ' daily_startup phase=managed') in line:
            if (ACCOUNT + ' paused:') in line:
                paused_at = datetime.strptime(line[:19], '%Y-%m-%d %H:%M:%S').timestamp()
            break
    if paused_at is None:
        return False
    # no log line is written on resume: the latest successful 'resume' command (created = expires - 300) decides
    db = sqlite3.connect(ROOT / 'data-runtime/remote.sqlite3')
    try:
        row = db.execute("select max(expires) from commands where account=? and action='resume' and status='succeeded'",
                         (ACCOUNT,)).fetchone()
    finally:
        db.close()
    resumed_at = (row[0] - 300) if row and row[0] else 0
    return paused_at > resumed_at


def tier_ok(im):
    """The list shows this run's grade (stars-only template in the filter bar area)."""
    if TIER == 'teal3':
        return score(im, 'filter_ok') > .95
    return float(cv2.matchTemplate(np.ascontiguousarray(im[200:330, 700:1100]), TPL['filter_' + TIER], cv2.TM_CCOEFF_NORMED).max()) > .95


def info_rows(im):
    if score(im, 'filter_bar') < .9:         # a replay battle's gold floor passed the colour test (22:55)
        return []
    c = im[:, 1285:1300].astype(int)
    m = ((c[..., 0] > 115) & (c[..., 0] - c[..., 2] > 70) & (c[..., 1] > 70)).mean(1) > .8
    rows, s = [], None
    for y in range(300, 1000):
        if m[y] and s is None:
            s = y
        if not m[y] and s is not None:
            if 60 <= y - s <= 130:
                rows.append((s + y) // 2)
            s = None
    return rows


def score960(im, k):
    small = cv2.resize(im, (960, 540), interpolation=cv2.INTER_AREA)
    return float(cv2.matchTemplate(small, TPL960[k], cv2.TM_CCOEFF_NORMED).max())


def village_ready(im):
    """Close the exit dialog (아니오) and a building menu, so the village 전투 button shows. Returns a fresh shot."""
    if score960(im, 'exit_dialog') > .9:
        tap(960, 650, 2); im = shot()                                       # 아니오
    if score960(im, 'battle_btn') < .9 and score960(im, 'building_menu') > .9:
        for gx, gy in ((455, 864), (545, 834), (960, 200), (1300, 420)):    # manager's deselect spot first
            tap(gx, gy, 2); im = shot()
            if score960(im, 'exit_dialog') > .9:
                tap(960, 650, 2); im = shot()
            if score960(im, 'battle_btn') > .9:
                break
    return im


_ARENA_RULES = None


def arena_building(im):
    """1000-px tap point of the arena building on the battle map, only when the manager's own verified battle-map
    anchors (profiles/templates/arena rules arena_world*, threshold 0.965) all match; else None."""
    global _ARENA_RULES
    import json as _json
    root = ROOT / 'profiles/templates/arena'
    if _ARENA_RULES is None:
        rules = _json.loads((root / 'rules.json').read_text(encoding='utf8'))
        _ARENA_RULES = [(rules[k], {a['file']: np.asarray(Image.open(root / a['file']).convert('RGB'), dtype=np.float32)
                                     for a in rules[k]['anchors']})
                        for k in ('arena_world', 'arena_world_account1') if k in rules]
    small = np.asarray(Image.fromarray(im).resize((1000, 562)), dtype=np.float32)
    for rule, tpls in _ARENA_RULES:
        ok = True
        for a in rule['anchors']:
            if a.get('match'):
                ok = False; break
            x1, y1, x2, y2 = a['roi']; t = tpls[a['file']]; h, w = t.shape[:2]
            scene = small[max(0, y1 - 3):y2 + 3, max(0, x1 - 3):x2 + 3]
            if scene.shape[0] < h or scene.shape[1] < w:
                ok = False; break
            _, _, (x, y), _ = cv2.minMaxLoc(cv2.matchTemplate(scene, t, cv2.TM_SQDIFF))
            if 1 - float(np.mean(np.abs(scene[y:y + h, x:x + w] - t))) / 255 < a.get('threshold', .965):
                ok = False; break
        if ok:
            return rule['xy']
    return None


def manager_deselect(max_age=1800):
    """2026-12-02 22:38: all three accounts paused in the village with the battle facility selected (bottom menu
    연속전투/탐색전투/차원이동…, replay_tpl/repeat_menu_960.png 0.96-1.0, other screens <= 0.6) — no 전투 button. The
    manager's own recogniser reports a verified empty-ground point for that frame ('deselect_xy', 1000 px) in its
    latest dungeon_home observation; the account is paused, so the screen is still that frame. None when no fresh one."""
    import re
    from datetime import datetime
    with open(ROOT / 'data-runtime/runtime.log', 'rb') as fh:
        fh.seek(0, 2); fh.seek(max(0, fh.tell() - 4000000))
        tail = fh.read().decode('utf8', 'replace').splitlines()
    for line in reversed(tail):
        if (ACCOUNT + ' observed=') not in line:
            continue
        if (ACCOUNT + ' observed=dungeon_home') not in line or "'menu': 'repeat'" not in line:
            return None                      # the manager's last look was another screen
        try:
            age = time.time() - datetime.strptime(line[:19], '%Y-%m-%d %H:%M:%S').timestamp()
        except ValueError:
            return None
        m = re.search(r"'deselect_xy': \[(\d+(?:\.\d+)?), (\d+(?:\.\d+)?)\]", line)
        return (float(m.group(1)), float(m.group(2))) if m and age <= max_age else None
    return None


_GROUND = None
_LIVE = None


def ground_point(im):
    """Same algorithm and template as the manager's ArenaCycle.locate_ground (swmanager/arena.py 688): a verified empty
    grass point on the village (1000-px coordinates) or None. Only called on a verified village screen."""
    global _GROUND
    if _GROUND is None:
        _GROUND = np.asarray(Image.open(ROOT / 'profiles/templates/arena/home_clear_ground.png').convert('RGB'), dtype=np.float32)
    normalized = Image.fromarray(im).resize((1000, 562))
    scene = np.asarray(normalized, dtype=np.float32)[350:550, 130:500]
    h, w = _GROUND.shape[:2]
    _, _, (x, y), _ = cv2.minMaxLoc(cv2.matchTemplate(scene, _GROUND, cv2.TM_SQDIFF))
    if 1 - float(np.mean(np.abs(scene[y:y + h, x:x + w] - _GROUND))) / 255 >= .985:
        return [130 + x + w // 2, 350 + y + h // 2]
    reference = np.median(_GROUND, axis=(0, 1)); candidates = []
    for yy in range(350, 412, 16):
        for xx in range(130, 357, 16):
            patch = np.asarray(normalized.crop((xx, yy, xx + 64, yy + 64)), dtype=float)
            median = np.median(patch, axis=(0, 1))
            green = (patch[..., 1] > patch[..., 0] * 1.1) & (patch[..., 0] > patch[..., 2] * 1.5)
            if green.mean() >= .995 and np.max(abs(median - reference)) <= 30 and patch.std(axis=(0, 1)).max() < 6:
                candidates.append((float(patch.std()), [xx + 32, yy + 32]))
    return min(candidates, key=lambda item: item[0])[1] if candidates else None


def running_window(im):
    """2026-12-02 22:51: a running repeat-battle window (진행 횟수 n/30, '연속 전투 종료') over the village. The manager's
    own templates (profiles live/running_return + running_stop, same ROIs): 1.000 on live running windows, the 30/30
    result window and other screens do not pass. Folding it (running_return, the manager's own fold button) keeps
    the batch running."""
    global _LIVE
    if _LIVE is None:
        _LIVE = {k: np.asarray(Image.open(ROOT / 'profiles/templates/live' / (k + '.png')).convert('RGB'))
                 for k in ('running_return', 'running_stop')}
    if im.shape[1] != 1920:
        im = np.asarray(Image.fromarray(im).resize((1920, 1080)))
    for k, (x1, y1, x2, y2), th in (('running_return', (1762, 116, 1835, 190), .98), ('running_stop', (840, 904, 1105, 958), .975)):
        reg = np.ascontiguousarray(im[y1 - 13:y2 + 13, x1 - 13:x2 + 13])
        if float(cv2.matchTemplate(reg, _LIVE[k], cv2.TM_CCOEFF_NORMED).max()) < th:
            return False
    return True


def guild_screen(im):
    """2026-12-02 20:08 희옥: blind taps entered 길드전 라이벌 and started a guild battle (user plays guild war by hand)."""
    return score960(im, 'guild_menu') > .85 or score960(im, 'guild_rival') > .85


def to_replay_list():
    """Village -> replay list with this run's grade. Every tap needs a verified screen first; on anything unexpected
    (a building menu, the monster screen, a guild screen) it stops without input and the manager takes over.
    2026-12-02 20:00: fixed-position taps on a differently panned village / battle map opened the rune screen (다에)
    and 길드전 라이벌 where one tap started a guild battle (희옥). The ground taps and the BACK key are gone."""
    for attempt in range(3):
        im = close_pack(shot())
        if guild_screen(im):
            state('navigating', 'guild screen - stopped without input'); return False
        if info_rows(im) and tier_ok(im):
            return True
        if score(im, 'lobby') < .95 and score(im, 'cards') < .95 and score(im, 'replay_tab') < .8:
            if score960(im, 'exit_dialog') > .9:
                tap(960, 650, 2); im = shot()                               # '게임을 종료하시겠습니까?' -> 아니오
            if running_window(im):
                tap(1798, 153, 3); im = shot()                              # fold (batch keeps running)
            if score960(im, 'battle_btn') < .9 and score960(im, 'repeat_menu') > .9:
                xy = ground_point(im) or manager_deselect()
                if xy:
                    tap(round(xy[0] * 1.92), round(xy[1] * 1.92), 2); im = shot()   # manager-verified empty ground
            # 22:37 다에: paused inside the normal arena window (wing drain) -> its 월드 아레나 tab opens the lobby
            if score960(im, 'arena_window') > .95:
                tap(528, 72, 4); im = shot()
            if score960(im, 'battle_btn') > .9:
                tap(1076, 970, 3); im = close_pack(shot())                  # village 전투 (verified button)
            if guild_screen(im):
                state('navigating', 'guild screen - stopped without input'); return False
            xy = arena_building(im)
            if xy:
                tap(round(xy[0] * 1.92), round(xy[1] * 1.92), 3); im = shot()   # verified arena building
        if score(im, 'cards') > .95:
            tap(955, 500, 5); im = shot()                                   # 월드 아레나 card (verified card screen)
        if score(im, 'notice_ok') > .95:
            tap(1128, 650, 2); im = shot()                                  # '지원 몬스터 명단 갱신' 확인
        if score(im, 'lobby') > .95:
            tap(1268, 985, 4); tap(280, 375, 3)                             # 관전 -> 리플레이 tab (verified lobby)
            im = shot()
        # 2026-11-30 00:16 다에: a first-opened list shows the default '추천' filter; the replay window is recognised
        # by its selected '리플레이' tab (replay_tpl/replay_tab.png: window 0.97-1.0, other screens <= 0.15).
        if score(im, 'replay_tab') > .8 and not tier_ok(im):
            tap(620, 262, 2); tap(660, 885, 3); tap(920, 262, 2); tap(*TIER_TAP[TIER], 3)   # 등급별 -> this run's grade
            im = shot()
        if info_rows(im) and tier_ok(im):
            return True
        fail_dir = ROOT / 'qa-native/replay-study-fail'; fail_dir.mkdir(parents=True, exist_ok=True)
        Image.fromarray(shot()).resize((960, 540)).save(fail_dir / ('%s-%s-%d.jpg' % (ACCOUNT, time.strftime('%m%d-%H%M%S'), attempt + 1)), quality=80)
        state('navigating', 'attempt %d failed' % (attempt + 1))
        time.sleep(3)
    return False


def back_to_village():
    """Close the replay window and leave the arena (뒤로가기 twice); the manager's resume handles the rest."""
    for _ in range(3):
        im = shot()
        if info_rows(im) or score(im, 'replay_tab') > .8:
            tap(1736, 156, 3)                                               # close the 월드 아레나 window
            continue
        if score(im, 'lobby') > .95:
            tap(1830, 980, 4)                                               # 뒤로가기
            continue
        break


STOP.unlink(missing_ok=True)
# 2026-11-29 22:57: started while the account sat on the replay list (an earlier run) -> the manager's pause
# transition did not know that screen and waited 6 min. Leave the arena window first.
im = shot()
if info_rows(im) or score(im, 'lobby') > .95 or score(im, 'replay_tab') > .8:
    back_to_village()
state('pausing', '관리 일시정지 요청')
queue('pause')
t0 = time.time()
while not paused() and time.time() - t0 < 360:
    time.sleep(5)
if not paused():
    state('failed', '6분 안에 일시정지 확인 못 함'); sys.exit(1)
time.sleep(5)
# 2026-12-02 17:00 옥절: restarted while a replay was playing -> playing / result / '다시보기·그만하기' menu were not
# handled and navigation failed 3 times. Finish such a replay first (same templates as replay_watch.back_to_list),
# stopping as soon as the list, the village or the arena screens show.
_MENU = np.asarray(Image.open(ROOT / 'tools/claude/replay_stop_menu.png').convert('RGB'))
_END = np.asarray(Image.open(ROOT / 'tools/claude/replay_end_vs.png').convert('RGB'))


def finish_open_replay(limit=600):
    t0 = time.time()
    while time.time() - t0 < limit:
        im = shot()
        if info_rows(im) or score960(im, 'battle_btn') > .9 or score(im, 'lobby') > .95 or score(im, 'cards') > .95                 or score(im, 'replay_tab') > .8:
            return True
        # 22:41-22:51: the village with a building selected, the arena window or a running batch window are not a
        # replay either — waiting 10 min for them only delayed the navigation
        if score960(im, 'repeat_menu') > .9 or score960(im, 'arena_window') > .95 or running_window(im) or guild_screen(im):
            return True
        if float(cv2.matchTemplate(np.ascontiguousarray(im[480:700, 1050:1550]), _MENU, cv2.TM_CCOEFF_NORMED).max()) > .8:
            tap(1304, 584, 5)                                              # 그만하기 (replay_watch STOP)
            continue
        if float(cv2.matchTemplate(np.ascontiguousarray(im[440:640, 820:1100]), _END, cv2.TM_CCOEFF_NORMED).max()) > .8:
            tap(960, 900, 3)
            continue
        time.sleep(3)
    return False


# 2026-12-02 21:50 (user: '수집이 효율적이고 제대로 된 우상향인지 점검'): rounds instead of one long watch.
#  * the watcher leaves when the list has no unseen match (exit 3): the manager gets the account back and the list
#    is opened again WAIT_EMPTY later (red lists hold ~100 matches; 옥절 used red1 up in 3 h and then sat idle 28 min)
#  * list lost (4) / grade changed (5): navigate again (verified taps only), at most 2 times in a row
#  * 21:27 옥절: the manager (restarted 19:13, pause flags cleared) took the account back while the watcher kept
#    running. When the account is not paused any more: ask once more, and if the manager does not pause it within
#    a minute, stop the watcher at once without any input.
WAIT_EMPTY = 40 * 60
# 2026-12-04 20:0x (user: "탐색은 무조건" / "월보는 2시간에한번 … 월드아레나 진행중일땐 안해도 되지만 다른건 해야지"):
# 옥절 13:39~20:02 sat on a finished exploration and World Boss 0/3 under this run. Every 20 s tools/claude/
# replay_chores.py says whether exploration or the World Boss check is due; then the watcher leaves between
# matches (the stop file, content CHORE_MARK), the manager gets the account until they are handled, and recording
# goes on. A real stop request (the stop file with other content) still ends the run.
sys.path.insert(0, str(ROOT / 'tools/claude'))
import replay_chores  # noqa: E402
CHORE_MARK = 'chores'
chore_last = {}
chore_due = []


def chore_check():
    try:
        return replay_chores.due(ACCOUNT, chore_last)
    except Exception as exc:                      # a ledger read failure never stops the recording
        print(time.strftime('%H:%M:%S'), ACCOUNT, 'chore check failed:', exc, flush=True)
        return []


def real_stop():
    try:
        return STOP.exists() and STOP.read_text(encoding='utf8').strip() != CHORE_MARK
    except OSError:
        return STOP.exists()


def pause_manager(limit=360):
    state('pausing', '관리 일시정지 요청')
    queue('pause')
    t0 = time.time()
    while not paused() and time.time() - t0 < limit:
        time.sleep(5)
    if not paused():
        return False
    time.sleep(5)
    return True


def run_round():
    global chore_due
    chore_due = chore_check()
    if chore_due:
        return 'chores'                           # still in the village: hand it to the manager first
    state('navigating', '열린 리플레이 정리')
    finish_open_replay()
    state('navigating', '리플레이 목록으로 이동')
    if not to_replay_list():
        return 'nav'
    state('recording', '녹화 중')
    watch = subprocess.Popen([PY, '-X', 'utf8', '-u', str(ROOT / 'tools/claude/replay_watch.py'), str(N - recorded()),
                              ACCOUNT, TIER], cwd=str(ROOT),
                             stdout=open(ROOT / 'data-runtime/replay-focus.log', 'a', encoding='utf8'),
                             stderr=subprocess.STDOUT)
    while watch.poll() is None:
        if STOP.exists():
            # 2026-11-29 22:55: terminating mid-tap left a replay playing; replay_watch.py leaves between matches
            # when it sees the stop file — wait for it (a replay is at most ~10 min), kill only after 16 min.
            state('stopping', '중지 요청 → 현재 경기 끝나면 정리')
            try:
                watch.wait(16 * 60)
            except subprocess.TimeoutExpired:
                watch.kill()
            return 'stop'
        chore_due = chore_check()
        if chore_due:
            STOP.write_text(CHORE_MARK, encoding='utf8')
            state('yielding', ' · '.join(t for _, t in chore_due) + ' → 현재 경기 끝나면 관리에 넘김')
            try:
                watch.wait(16 * 60)
            except subprocess.TimeoutExpired:
                watch.kill()
            if not real_stop():
                STOP.unlink(missing_ok=True)
            return 'stop' if real_stop() else 'chores'
        if not paused():
            state('recording', '관리자가 일시정지 해제함 → 다시 일시정지 요청')
            if not pause_manager(60):
                watch.kill()
                return 'taken'
        state('recording', '녹화 중')
        time.sleep(20)
    return watch.returncode


def leave_replay():
    """a replay left playing: run it to its result / menu, then back to the list (verified menus only)"""
    subprocess.run([PY, '-X', 'utf8', '-c', 'import sys;sys.argv=["x","0","%s"];__file__=r"%s";'
                    'exec(open(__file__,encoding="utf8").read().split("seen = set()")[0]);back_to_list(600)' % (
                        ACCOUNT, ROOT / 'tools/claude/replay_watch.py')], cwd=str(ROOT), capture_output=True)


lost = 0
nav_fail = 0
while True:
    rc = run_round()
    if rc == 'taken':
        state('stopped', '관리자가 계정을 운영 중 → 수집 중지(입력 없음)')
        sys.exit(0)
    if rc == 'nav':
        back_to_village(); queue('resume')
        nav_fail += 1
        # 22:38-23:05: a dungeon result window / popup the study must not touch -> the manager handles it; try again
        if nav_fail > 6 or STOP.exists():
            state('failed', '리플레이 목록 이동 실패 → 관리 재개'); sys.exit(1)
        state('waiting', '목록 이동 실패(%d/6) → 관리 재개, %s 재시도' % (
            nav_fail, time.strftime('%H:%M', time.localtime(time.time() + 600))))
        t0 = time.time()
        while time.time() - t0 < 600 and not STOP.exists():
            time.sleep(20)
        if STOP.exists() or not pause_manager():
            state('failed', '재시도 일시정지 실패 또는 중지'); sys.exit(1)
        continue
    nav_fail = 0
    if rc == 'chores':
        back_to_village(); queue('resume')
        keys = [k for k, _ in chore_due]
        for k in keys:
            chore_last[k] = time.time()
        text = ' · '.join(t for _, t in chore_due)
        state('waiting', text + ' → 관리 재개(탐색·월드보스) · 끝나면 수집 계속')
        print(time.strftime('%H:%M:%S'), ACCOUNT, 'yield to the manager:', text, flush=True)
        t0 = time.time()
        while not STOP.exists() and not replay_chores.done(ACCOUNT, keys, t0):
            time.sleep(20)
        if STOP.exists():
            break
        if not pause_manager():
            state('failed', '관리 일시정지 확인 못 함(탐색·월드보스 뒤)'); sys.exit(1)
        continue
    if rc != 'stop':
        leave_replay()
    if rc in (4, 5) and lost < 2 and not STOP.exists():
        lost += 1
        state('navigating', '목록 다시 열기 (%s)' % ('목록 소실' if rc == 4 else '등급 바뀜'))
        back_to_village()
        continue
    lost = 0
    back_to_village()
    if rc == 3 and recorded() < N and not STOP.exists():
        queue('resume')
        state('waiting', '새 경기 없음 → 관리 재개, %s에 다시 수집' % time.strftime('%H:%M', time.localtime(time.time() + WAIT_EMPTY)))
        t0 = time.time()
        while time.time() - t0 < WAIT_EMPTY and not STOP.exists():
            time.sleep(20)
        if STOP.exists():
            break
        if not pause_manager():
            state('failed', '6분 안에 일시정지 확인 못 함'); sys.exit(1)
        continue
    break
queue('resume')
STOP.unlink(missing_ok=True)
state('done', '%d경기 녹화 · 관리 재개' % recorded())
