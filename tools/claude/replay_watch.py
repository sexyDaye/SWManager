"""2026-11-29 user: "리플레이 … 적을 스킬분배를 어떻게하고 어떤걸 최우선으로 잡는지 보고 공부해서 로직 업데이트" /
"녹화를 뜨는 파이썬을 만들던지 해서 … 데이터 수집".

Plays World Arena replays on a paused account whose replay list is open (관전 → 리플레이, 결과 미리보기 ON) and records
every unit's HP bar over time (~1 frame/s). Only matches without a light/dark monster 옥절 does not own are watched.
Output, one JSON per replay: data-runtime/replay-focus.jsonl
  {key, by, at, left:[picks], right:[picks], left_result, slots:{'bottom:0': cid, ...}, series:{slot: [[t, hp], ...]},
   frames}
Evidence: qa-native/replay-focus/<key>-NNN.jpg every ~15 s.

Battle layout (verified 2026-11-29 18:40 on a 심판자 3 replay): bottom row = popup LEFT player, units left→right in popup
order [single, outer-column top, outer-column bottom, inner-column top, inner-column bottom] minus the banned one;
top row = popup RIGHT player, right→left in [inner top, inner bottom, outer top, outer bottom, single] minus banned.

Usage: .venv/Scripts/python.exe -X utf8 -u tools/claude/replay_watch.py 10 [account2|account3]
Then:  .venv/Scripts/python.exe -X utf8 tools/claude/analyze_replay_focus.py
"""
import hashlib
import os
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rec_store import save_banner  # noqa: E402
sys.path.insert(0, str(ROOT))
from rta_local.portraits import popup_pick, scores  # noqa: E402

ADB = 'C:/Program Files/Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe'
N = int(sys.argv[1]) if len(sys.argv) > 1 else 10
ACCOUNT = sys.argv[2] if len(sys.argv) > 2 else 'account2'
SERIAL = {'account1': '127.0.0.1:16384', 'account2': '127.0.0.1:16416', 'account3': '127.0.0.1:16448'}[ACCOUNT]
OUT = ROOT / 'data-runtime/replay-focus.jsonl'
SHOTS = ROOT / 'qa-native/replay-focus'
SHOTS.mkdir(parents=True, exist_ok=True)
INFO_Y = (435, 660, 885)
CLOSE, REFRESH, YES, STOP = (1268, 368), (1636, 264), (790, 650), (1304, 584)
LEFT = [(508, 614), (608, 566), (704, 566), (608, 668), (704, 668)]
RIGHT = [(1152, 614), (956, 566), (1052, 566), (956, 668), (1052, 668)]
LEFT_ORDER = [0, 1, 3, 2, 4]    # screen left -> right (bottom row)
RIGHT_ORDER = [1, 3, 2, 4, 0]   # screen right -> left (top row)
H = 40
MAX_SECONDS = 15 * 60
# 2026-12-02 17:10: '등급별 ▼' part only, same on every grade (the old teal-3 bar scored 0.85 on red lists -> no rows)
FILTER_TPL = np.asarray(Image.open(Path(__file__).with_name('replay_tpl') / 'filter_bar.png').convert('RGB'))
TIER = sys.argv[3] if len(sys.argv) > 3 else None   # 'red1'/'red2'/'red3'/'teal3' list filter of this run
MENU_TPL = np.asarray(Image.open(Path(__file__).with_name('replay_stop_menu.png')).convert('RGB'))
END_TPL = np.asarray(Image.open(Path(__file__).with_name('replay_end_vs.png')).convert('RGB'))
CLOSE_TPL = np.asarray(Image.open(Path(__file__).with_name('replay_popup_close.png')).convert('RGB'))

kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
owned = {str(c) for c in json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))['favorites']}
owned |= {str(u['master']) for u in json.loads((ROOT / 'data-runtime/account2-wa-builds.json').read_text(encoding='utf8'))['units']}
owned |= {str(c) for c in json.loads((ROOT / 'data-reference/target-traits.json').read_text(encoding='utf8')).get('owned', {}).get('account2', [])}


def adb(*a):
    return subprocess.run([ADB, '-s', SERIAL, *a], capture_output=True)


def tap(x, y):
    adb('shell', 'input', 'tap', str(x), str(y))


def shot():
    return np.asarray(Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p').stdout)).convert('RGB'))


def nm(c):
    m = kb.get(str(c)) or {}
    return m.get('name_ko') or m.get('name') or str(c)


def read_side(im, centres):
    out = []
    for x, y in centres:
        crop = im[y - H:y + H, x - H:x + H]
        ranked = scores(crop)
        # 2026-12-03 (design 34 §7.13 A1): scores()[0] misread collab elemental variants (슈타르크 불 for 풍 …) — use the
        # live reader's near-tie rule (colour, then picture twins by World Arena pick rate); ambiguous -> None (skipped)
        # 2026-12-03 15:5x (§7.13 A6): same-family variant ties (collab: same face, other background/clothes) by the whole
        # tile's colour layout, the rest by resolve()
        best, _rule = popup_pick(crop, ranked)
        cid, sc = (str(best[1]), round(float(best[0]), 3)) if best else (None, round(float(ranked[0][0]), 3) if ranked else 0)
        sat = float((crop.max(2).astype(int) - crop.min(2)).mean())
        badge = im[y + 16:y + 42, x - 42:x - 14].astype(int)
        red = float(((badge[..., 0] > 170) & (badge[..., 1] < 90) & (badge[..., 2] < 90)).mean())
        out.append({'cid': cid if sc >= .85 else None, 'score': sc, 'banned': sat < 32, 'leader': red > .25,
                    'name': nm(cid) if cid else None})
    return out


def result_side(im, x, dy=0):
    reg = im[478 + dy:504 + dy, x - 45:x + 45].astype(int)
    txt = reg[(reg.max(2) > 180)]
    if not len(txt):
        return None
    return 'win' if txt[:, 1].mean() > .75 * txt[:, 0].mean() else 'lose'


def bars(im):
    """HP fills on a 1000x562 frame: [(row, x, y, w)], same colour rule as the live enemy reader + level disc."""
    small = cv2.resize(im, (1000, 562), interpolation=cv2.INTER_AREA)
    r, g, b = (small[..., i].astype(float) for i in range(3))
    m = ((g > 80) & (g > r * 1.35) & (b < 120)).astype(np.uint8)
    m[:20] = 0; m[480:] = 0
    _, _, st, _ = cv2.connectedComponentsWithStats(m)
    out = []
    for x, y, w, h, area in st[1:]:
        if not (1 <= w <= 115 and 3 <= h <= 12 and area >= w * 2):
            continue
        disc = small[max(0, y - 12):y + 20, max(0, x - 38):max(0, x - 5)]
        white = (disc.min(2) > 170) & (disc.max(2).astype(int) - disc.min(2) < 80)
        # 2026-11-29 19:15: green skill effects made 60+ candidates per frame (status scan of all of them stalled
        # the recording ~5 s). A real bar has the full dark top frame (85/85 px), its ATB track below and the white
        # level disc (>= 150 px); measured on 3 battle frames, effects reach top 3-76 or disc < 120.
        top = small[max(0, y - 7):y, x:x + 85]
        track = small[y + h:y + 22, x:x + 85]
        if top.shape[1] != 85 or not track.size or white.sum() < 140:
            continue
        if (top.max(2) < 120).sum(1).max() < 80 or ((track.max(2) < 110).sum(1) >= 60).sum() < 2:
            continue
        hit = next((o for o in out if abs(o[1] - x) <= 6 and abs(o[2] - y) <= 14), None)
        if hit:  # the fill is drawn in two green bands; keep the wider one
            hit[3] = max(hit[3], int(w)); continue
        out.append(['top' if y < 200 else 'bottom', int(x), int(y), int(w)])
    return [tuple(o) for o in out]


def info_rows(im):
    """y centres of the '정보' buttons (tan, x 1285-1300) on the replay list (rows move when scrolled).
    2026-11-29 22:55: gold floor pixels of a replay battle passed the colour test (stop left a replay playing), so
    the list's filter bar (등급별 + stars, tools/claude/replay_tpl/filter_ok.png) must be visible too."""
    if float(cv2.matchTemplate(np.ascontiguousarray(im[200:330, 400:1100]), FILTER_TPL, cv2.TM_CCOEFF_NORMED).max()) < .9:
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


REC = ROOT / 'qa-native/replay-rec'
LOGS = ROOT / 'data-runtime/replay-rec'
LOGS.mkdir(parents=True, exist_ok=True)
FPS = 8            # analysis frames per second (renderer capture, not ADB)
SAVE_EVERY = .1    # recording: a 960x540 frame on every capture (~8/s). 2026-12-02 design 34 §7.4-6: the turn's skill
                   # bar shows for ~0.3-1 s; every 0.25 s (really ~0.33 s) missed short ones (tools/ml/turns.py)
STATUS_EVERY = 1.0 # status icons (CC/buffs) of every unit once a second
_renderer = None


def renderer():
    """2026-11-29 19:00: the MuMu renderer DLL (same as the live engine) gives 100+ fps; ADB screencap gave ~1 fps."""
    global _renderer
    if _renderer is None:
        from rta_local.renderer import MuMuRenderer
        idx = {'account1': 0, 'account2': 1, 'account3': 2}[ACCOUNT]
        r = MuMuRenderer.for_device(ADB, Path('C:/Program Files/Netease/MuMuPlayer/vms/MuMuPlayerGlobal-12.0-%d/configs/vm_config.json' % idx).resolve())
        r._open()
        _renderer = r
    return _renderer


def grab():
    try:
        return np.asarray(renderer()._capture())
    except Exception:
        return shot()


def watch_one(info):
    """Replay already confirmed. Every frame: HP bars + skill banner; every second: status icons of all units.
    Writes the per-frame log data-runtime/replay-rec/<key>.jsonl, the recording qa-native/replay-rec/<key>/f*.jpg
    and full-resolution banner frames qa-native/replay-rec/<key>/banner-*.png. Returns (series, frames)."""
    from rta_local.skill_banner import find_array
    from rta_local.status_effects import StatusIcons
    icons = StatusIcons()
    folder = REC / info['key']; folder.mkdir(parents=True, exist_ok=True)
    log = open(LOGS / ('%s.jsonl' % info['key']), 'w', encoding='utf8')
    series, t0, last_bars, frames, started = {}, time.time(), time.time(), 0, False
    last_save = last_status = -9.0
    # 2026-12-02 design 34 §7.4-6: every banner box of a frame is tracked on its own. Only boxes[0] was followed,
    # so a passive banner ('금고아(패시브)+3') shown with a skill banner hid the skill (= a missed turn).
    live = []       # [{'first','last','box','score','im','w'}]
    nb = 0

    def flush_banner(b):
        nonlocal nb
        nb += 1
        name = 'banner-%03d.png' % nb
        # 2026-11-30 21:40: only the banner strip is kept (full frames were 2.6 MB each, 86.6 GB in total)
        save_banner(folder, name, b['im'], b['box'])
        log.write(json.dumps({'t': b['first'], 'event': 'banner', 'box': b['box'], 'end': b['last'],
                              'file': name}) + chr(10))

    while time.time() - t0 < MAX_SECONDS:
        tick = time.time()
        im = grab(); now = round(time.time() - t0, 2); frames += 1
        small = cv2.resize(im, (1000, 562), interpolation=cv2.INTER_AREA)
        found = bars(im)
        row = {'t': now, 'bars': [list(b) for b in found]}
        # 2026-11-29 19:03 account3 27fb59d4: one stray bar on the VS intro 'started' the battle, then 8 s without
        # bars ended the recording at 11 s. The battle starts with >= 4 bars; it is alive while >= 2 are visible.
        if len(found) >= 4:
            started = True
        if started and len(found) >= 2:
            last_bars = time.time()
        if found:
            for side, x, y, w in found:
                key = '%s:%d' % (side, round(x / 10) * 10)
                series.setdefault(key, []).append([now, w])
        boxes = find_array(small) if started else []  # the VS intro portraits read as banners
        for box in boxes:
            x, y, w, h = box
            patch = small[y:y + h, x:x + w].astype(np.int16)
            score = float(((patch.min(2) > 228) & (patch.max(2) - patch.min(2) < 30)).mean() * (patch.max(2) < 70).mean())
            same = next((b for b in live if now - b['last'] <= .6 and abs(b['box'][0] - x) + abs(b['box'][1] - y) <= 30), None)
            if same:
                same['last'] = now
                # keep the widest view of the text (the name grows while the banner slides in)
                if w > same['w'] + 4 or (w >= same['w'] - 4 and score > same['score']):
                    same.update(score=score, box=[int(v) for v in box], im=im, w=w)
            else:
                live.append({'first': now, 'last': now, 'box': [int(v) for v in box], 'score': score, 'im': im, 'w': w})
        if boxes:
            row['banner'] = [int(v) for v in boxes[0]]
            if len(boxes) > 1:
                row['banners'] = [[int(v) for v in b] for b in boxes]
        for b in [b for b in live if now - b['last'] > .6]:
            flush_banner(b)
            live.remove(b)
        if found and now - last_status >= STATUS_EVERY:
            last_status = now
            st = icons.scan_units(Image.fromarray(im), [(x, y) for _, x, y, _ in found[:12]])
            row['status'] = [{'bar': [side, x, y], 'debuffs': sorted(o['debuffs']), 'buffs': sorted(o['buffs']),
                              'turns': o['turns']} for (side, x, y, _), o in zip(found[:12], st) if o['debuffs'] or o['buffs']]
        if now - last_save >= SAVE_EVERY:
            last_save = now
            fname = 'f%05d.jpg' % int(now * 100)
            Image.fromarray(cv2.resize(im, (960, 540), interpolation=cv2.INTER_AREA)).save(folder / fname, quality=72)
            row['frame'] = fname
        # 2026-11-29 19:10: the WIN/LOSE + VS result band ends the replay (stray 1-8 px 'bars' kept the first test
        # recording running 10 min past the end). Template from the result screen: end >= .98, battle/intro <= .14.
        end = float(cv2.matchTemplate(np.ascontiguousarray(im[440:640, 820:1100]), END_TPL, cv2.TM_CCOEFF_NORMED).max())
        if started and end > .8:
            row['event'] = 'result'
            row['winner'] = 'left' if float(im[400:440, 380:560, 1].mean()) > float(im[400:440, 1340:1520, 1].mean()) else 'right'
        log.write(json.dumps(row) + chr(10))
        if started and end > .8:
            break
        if started and time.time() - last_bars > 8:
            break
        if not started and now > 60:
            break
        wait = 1 / FPS - (time.time() - tick)
        if wait > 0:
            time.sleep(wait)
    for b in sorted(live, key=lambda b: b['first']):
        flush_banner(b)
    Image.fromarray(im).save(folder / 'end.png')
    log.close()
    tap(960, 900); time.sleep(3)
    back_to_list(120)
    return series, frames


def slots_from(series):
    """Merge x buckets within 25 px into positions; bottom left->right, top right->left."""
    pos = {}
    for key, pts in series.items():
        row, x = key.split(':'); x = int(x)
        if len(pts) < 5:
            continue
        hit = next((k for k in pos if k[0] == row and abs(k[1] - x) <= 25), None)
        k = hit or (row, x)
        pos.setdefault(k, []).extend(pts)
    out = {}
    for row in ('bottom', 'top'):
        # the four most persistent positions are the units; effects/numbers make short-lived extra buckets
        best = sorted((k for k in pos if k[0] == row), key=lambda k: -len(pos[k]))[:4]
        ks = sorted(best, key=lambda k: k[1], reverse=(row == 'top'))
        for i, k in enumerate(ks):
            pts = sorted(pos[k])
            full = sorted(w for _, w in pts)[int(.95 * (len(pts) - 1))]
            out['%s:%d' % (row, i)] = {'x': k[1], 'full': full, 'hp': [[t, round(min(1, w / full), 3)] for t, w in pts]}
    return out


STOP_FILE = ROOT / 'data-runtime' / ('REPLAY_STOP-%s' % ACCOUNT)   # replay_study_run.py graceful stop
PAGES = 8  # 2026-11-29 18:35: 3 visible rows per refresh found no watchable match in 2 min; scroll the list


def load_seen():
    if OUT.exists():
        for l in OUT.read_text(encoding='utf8').splitlines():
            if l.strip():
                seen.add(json.loads(l)['key'])


def examine(y):
    """Open 정보 at row y; returns (key, left, right, result, watchable)."""
    tap(1348, y); time.sleep(1.6)
    im = shot()
    # 2026-11-29 18:40: the popup opens next to the tapped row, so after scrolling it moves; find its close button
    # (reference: row 435 -> close at y 365) and shift every coordinate by the same amount.
    reg = np.ascontiguousarray(im[150:1000, 1200:1340])
    res = cv2.matchTemplate(reg, CLOSE_TPL, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    if score < .9:
        return None
    cy = loc[1] + 150 + 25
    dy = cy - 365
    left = read_side(im, [(x, yy + dy) for x, yy in LEFT])
    right = read_side(im, [(x, yy + dy) for x, yy in RIGHT])
    lres = result_side(im, 508, dy)
    if lres is None and result_side(im, 1144, dy) is None:
        # 2026-11-30 다에: '결과 미리보기' OFF hides WIN/LOSE (and bans) -> switch it on once, read again.
        tap(500, 437 + dy); time.sleep(1.2)
        im = shot()
        left = read_side(im, [(x, yy + dy) for x, yy in LEFT])
        right = read_side(im, [(x, yy + dy) for x, yy in RIGHT])
        lres = result_side(im, 508, dy)
    tap(1270, cy); time.sleep(.8)
    ids = [p['cid'] for p in left + right]
    if sum(1 for i in ids if i) < 10 or sum(p['banned'] for p in left) != 1 or sum(p['banned'] for p in right) != 1:
        return None
    key = hashlib.sha1(json.dumps(ids).encode()).hexdigest()[:12]
    # 2026-11-30 18:30 (user: 리플레이 데이터 이름 검증): no popup image was kept, so the pick names could not be
    # checked against the screen later. Keep the popup (both teams' portraits) per replay, half size.
    try:
        pop = ROOT / 'qa-native/replay-popups'
        pop.mkdir(parents=True, exist_ok=True)
        Image.fromarray(cv2.resize(im, (960, 540), interpolation=cv2.INTER_AREA)).save(pop / (key + '.jpg'), quality=80)
    except Exception:
        pass
    ld = [p for p in left + right if (kb.get(p['cid']) or {}).get('element') in ('Light', 'Dark') and p['cid'] not in owned]
    return key, left, right, lres, [p['name'] for p in ld]


def record(key, y, left, right, lres, ld=()):
    tap(1560, y); time.sleep(2); tap(*YES); time.sleep(3)
    series, frames = watch_one({'key': key})
    slots = slots_from(series)
    lo = [left[i] for i in LEFT_ORDER if not left[i]['banned']]
    ro = [right[i] for i in RIGHT_ORDER if not right[i]['banned']]
    for row, team in (('bottom', lo), ('top', ro)):
        for i, p in enumerate(team):
            if '%s:%d' % (row, i) in slots:
                slots['%s:%d' % (row, i)]['cid'] = p['cid']
    # 2026-12-03 (설계 34 §7.13 A3/A6): 'reader' = 판독 규칙. 'popup2' = popup_pick(16:0x). 없거나 'resolve'(15:43~16:0x)면
    # tools/ml/replay_reread.py가 팝업 사진으로 다시 읽음
    rec = {'key': key, 'by': ACCOUNT, 'tier': TIER, 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'reader': 'popup2',
           'left': left, 'right': right,
           'left_result': lres, 'frames': frames, 'slots': slots, 'unowned_light_dark': list(ld),
           'layout_ok': sum(1 for k in slots if k.startswith('bottom')) == 4 and sum(1 for k in slots if k.startswith('top')) == 4}
    with open(OUT, 'a', encoding='utf8') as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + chr(10))
    # 2026-11-29 22:55: every 100 good recordings (all accounts together) -> automatic analysis (replay_learn.py)
    # 2026-11-30 16:40: detached, so stopping the recorder / restarting the manager does not kill a running analysis
    flags = (getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
             | getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        subprocess.Popen([sys.executable, '-X', 'utf8', str(ROOT / 'tools/claude/replay_learn.py')], cwd=str(ROOT),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags | getattr(subprocess, 'CREATE_BREAKAWAY_FROM_JOB', 0))
    except OSError:   # a job that forbids breakaway
        subprocess.Popen([sys.executable, '-X', 'utf8', str(ROOT / 'tools/claude/replay_learn.py')], cwd=str(ROOT),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    print(time.strftime('%H:%M:%S'), ACCOUNT, 'watched', key, 'frames', frames, 'layout_ok', rec['layout_ok'],
          ' '.join(p['name'] for p in lo), 'vs', ' '.join(p['name'] for p in ro), lres, flush=True)


def back_to_list(limit=900):
    """Restart safety: a replay left playing is run to its result screen, then '그만하기' returns to the list."""
    t0 = time.time()
    while time.time() - t0 < limit:
        im = shot()
        if info_rows(im):
            return True
        # 2026-11-29 19:20: after the result screen the '다시보기 / 그만하기' menu stayed open on both accounts for
        # 15 min (only the WIN/LOSE band was recognised). Menu template: menu 1.0, list/battle/result <= .22.
        if float(cv2.matchTemplate(np.ascontiguousarray(im[480:700, 1050:1550]), MENU_TPL, cv2.TM_CCOEFF_NORMED).max()) > .8:
            tap(*STOP); time.sleep(5)
            continue
        if float(cv2.matchTemplate(np.ascontiguousarray(im[440:640, 820:1100]), END_TPL, cv2.TM_CCOEFF_NORMED).max()) > .8:
            tap(960, 900); time.sleep(3)
            continue
        time.sleep(3)
    return False


seen = set()
load_seen()
print(time.strftime('%H:%M:%S'), ACCOUNT, 'back to list', back_to_list(), flush=True)
done = 0
checked = 0
print(time.strftime('%H:%M:%S'), ACCOUNT, 'start, already', len(seen), flush=True)
# 2026-12-02 21:50 옥절: the red1 list ran out of unseen matches at 21:00 (102 checked). The fixed REFRESH tap then
# lost the list, and for 28 min the loop kept swiping and tapping REFRESH every 5 min on whatever was on screen
# (the village, later the manager's dungeon window). Now: no swipe or tap unless the list (filter bar + rows, and this
# run's grade) is on screen; no REFRESH. Exit codes for replay_study_run.py:
#   0 done · 3 no unseen match in the whole list (study re-opens it later) · 4 list lost · 5 list grade changed
TIER_TPL = (np.asarray(Image.open(Path(__file__).with_name('replay_tpl') / ('filter_%s.png' % TIER)).convert('RGB'))
            if TIER and TIER.startswith('red') else None)


def list_ok(im):
    if not info_rows(im):
        return False
    if TIER_TPL is not None and float(cv2.matchTemplate(np.ascontiguousarray(im[200:330, 700:1100]), TIER_TPL,
                                                         cv2.TM_CCOEFF_NORMED).max()) < .95:
        print(time.strftime('%H:%M:%S'), ACCOUNT, 'list grade is not', TIER, flush=True)
        sys.exit(5)
    return True


while done < N:
    if not back_to_list(300):
        print(time.strftime('%H:%M:%S'), ACCOUNT, 'replay list not found for 5 min; leaving (no blind input)', flush=True)
        sys.exit(4)
    watched = lost = False
    if STOP_FILE.exists():
        print(time.strftime('%H:%M:%S'), ACCOUNT, 'stop requested; leaving between matches', flush=True)
        break
    for page in range(PAGES):
        im = shot()
        if not list_ok(im):
            lost = True      # a popup or a replay left open: back_to_list() deals with it, or the run ends (exit 4)
            break
        for y in info_rows(im):
            r = examine(y)
            if not r:
                continue
            key, left, right, lres, ld = r
            load_seen()
            if key in seen:
                continue
            seen.add(key); checked += 1
            # 2026-11-29 19:23: both accounts opened the same top row at the same moment (날아라두더지 vs 루나).
            # A match is claimed atomically before playing; the other account skips a claimed key.
            claim = ROOT / 'data-runtime/replay-claims' / key
            claim.parent.mkdir(exist_ok=True)
            # 2026-11-30: a second, looser claim per match — each side's monster FAMILIES (id without the element digit),
            # sorted — so two accounts that read one portrait as different element variants (프라하/기아나) still
            # see the same match as taken.
            fam = hashlib.sha1(json.dumps([sorted(str(p['cid'])[:-1] for p in left), sorted(str(p['cid'])[:-1] for p in right)]
                                          ).encode()).hexdigest()[:12]
            fam_claim = claim.parent / ('f-' + fam)
            try:
                os.close(os.open(str(claim), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError:
                continue
            try:
                os.close(os.open(str(fam_claim), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError:
                continue
            # 2026-11-29 19:00 user: 두 계정 모든 경기를 다 본다 (빛·암 미보유 경기도 집중·CC 판단은 참고할 가치) — tag only
            record(key, y, left, right, lres, ld)
            done += 1; watched = True
            break
        if watched or done >= N:
            break  # the list reloads to the top after a replay
        adb('shell', 'input', 'swipe', '1100', '885', '1100', '400', '800'); time.sleep(1.5)
    if lost:
        continue
    if not watched:
        print(time.strftime('%H:%M:%S'), ACCOUNT, 'no watchable match in', checked, 'checked; list used up', flush=True)
        sys.exit(3)
print(time.strftime('%H:%M:%S'), 'DONE watched', done, flush=True)
