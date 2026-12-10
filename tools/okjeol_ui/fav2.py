"""Favorites dialog editor v2 (account2, 2026-12-04 즐겨찾기 교체). Usage: fav2.py <plan.json> <element|a>b|keep> [--apply]
plan.json = {"add": [ids], "drop": [ids]}. Same screen assumptions as fav.py: the 조건 검색 dialog of the WA favorites editor
is open with all filters on; <a>b> toggles element a off and b on, then 검색. Walks the list pages and, with --apply, taps
the first copy of each `add` id that is unchecked and every checked copy of each `drop` id. Prints what it saw/did.
Never taps anything else (no 확인 — the caller confirms after checking a screenshot)."""
import subprocess, sys, io, time, json
import numpy as np
from pathlib import Path
from PIL import Image
from rta_local.portrait import DenseCatalogPortraits
ADB = r'C:/Program Files/Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe'; SER = '127.0.0.1:16544'
def adb(*a): return subprocess.run([ADB, '-s', SER, *a], capture_output=True, timeout=20)
def tap(x, y): adb('shell', 'input', 'tap', str(round(x * 1.92)), str(round(y * 1.92))); time.sleep(.7)
def cap(): return np.asarray(Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p').stdout)).convert('RGB'))
ELEM = {'water': 300, 'fire': 430, 'wind': 556, 'light': 683, 'dark': 810}
plan = json.load(open(sys.argv[1], encoding='utf-8'))
want, drop = set(map(str, plan.get('add', []))), set(map(str, plan.get('drop', [])))
apply = '--apply' in sys.argv
if sys.argv[2] != 'none':
    if sys.argv[2] == 'keep': tap(500, 488)
    else:
        a, b = sys.argv[2].split('>'); tap(ELEM[a], 381); tap(ELEM[b], 381); tap(500, 488)
    time.sleep(1.5)
dense = DenseCatalogPortraits(Path('data-reference/swarfarm'))
added, dropped, seen_checked = set(), [], {}
def rows(im):
    band = im[:, round(320 * 1.92):round(366 * 1.92)].astype(int)
    pink = ((band[..., 0] > 190) & (band[..., 1] < 140) & (band[..., 2] > 170)).mean(axis=1)
    ys = [y / 1.92 for y in range(round(150 * 1.92), round(470 * 1.92)) if pink[y] > .15]
    groups = []
    for y in ys:
        if groups and y - groups[-1][-1] < 6: groups[-1].append(y)
        else: groups.append([y])
    return [sum(g) / len(g) + 27 for g in groups if sum(g) / len(g) + 27 + 33 < 482 and sum(g) / len(g) + 27 - 33 > 160]
last = None
for page in range(14):
    im = cap(); ids_here = []
    for r, y in enumerate(rows(im)):
        first = page == 0 and r == 0
        for x in ((343, 427, 511, 595, 679, 763, 847) if first else (260, 343, 427, 511, 595, 679, 763, 847)):
            cx, cy = round(x * 1.92), round(y * 1.92)
            tile = np.ascontiguousarray(im[cy - 64:cy + 64, cx - 64:cx + 64])
            if tile.std() < 25: continue
            mid = dense.identify(tile); ids_here.append((mid, round(y)))
            ck = im[round((y - 33) * 1.92):round((y - 12) * 1.92), round((x - 30) * 1.92):round((x - 2) * 1.92)].astype(int)
            checked = float(((ck[..., 0] > 200) & (ck[..., 1] > 190) & (ck[..., 2] < 90)).mean()) > .04
            act = ''
            if mid in want and not checked and mid not in added and not seen_checked.get(mid): act = 'ADD'
            if mid in drop and checked: act = 'DROP'
            if checked: seen_checked[mid] = True
            if act and apply:
                tap(x, y)
                if act == 'ADD': added.add(mid); seen_checked[mid] = True
                else: dropped.append(mid)
            if mid in want or mid in drop or act or checked:
                print(page, x, round(y), mid, 'checked' if checked else '-', act, flush=True)
    if ids_here == last: break
    last = ids_here
    adb('shell', 'input', 'swipe', '1142', '840', '1142', '520', '1500'); time.sleep(1.2)
print('added', sorted(added), 'dropped', dropped, 'want-not-seen', sorted(want - set(seen_checked) - added))
