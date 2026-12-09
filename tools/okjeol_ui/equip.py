"""Equip planned World Arena runes for one monster (account2). Must start on its 룬 관리 screen.
Usage: equip.py <master_id> [slots e.g. 1,2,3] [--apply]
Per slot: set filter -> slot toggle -> main stat -> detailed sub filter -> OCR candidates ->
exact sub match -> 임시 각인. With --apply also presses 변경 적용 + 예 at the end."""
import io, json, re, subprocess, sys, time
from pathlib import Path
import numpy as np
import cv2
from PIL import Image
from swmanager.daily_missions import ocr_lines

ADB = r'C:/Program Files/Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe'; SER = '127.0.0.1:16416'
S = Path(__file__).resolve().parent
def adb(*a): return subprocess.run([ADB, '-s', SER, *a], capture_output=True, timeout=20)
def tap(x, y, wait=.8): adb('shell', 'input', 'tap', str(round(x * 1.92)), str(round(y * 1.92))); time.sleep(wait)
def cap(): return Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p').stdout)).convert('RGB')
def log(*a): print(*a, flush=True)

SET_POS = {1: (375, 150), 2: (458, 150), 3: (541, 150), 4: (624, 150), 5: (707, 150),
           6: (290, 235), 7: (375, 235), 8: (458, 235), 10: (541, 235), 11: (624, 235), 13: (707, 235),
           14: (290, 320), 15: (375, 320), 16: (458, 320), 17: (541, 320), 18: (624, 320), 19: (707, 320),
           20: (290, 405), 21: (375, 405), 22: (458, 405), 23: (541, 405), 24: (624, 405), 25: (707, 405)}
SLOT_POS = {1: (531, 127), 2: (570, 148), 3: (570, 188), 4: (531, 210), 5: (492, 188), 6: (492, 147)}
MAIN_POS = {8: (873, 157), 1: (716, 201), 2: (873, 201), 3: (716, 245), 4: (873, 245), 5: (716, 290), 6: (873, 290),
            9: (716, 334), 10: (873, 334), 11: (716, 378), 12: (873, 378)}
DETAIL_ROW = {8: 155, 1: 199, 2: 243, 3: 287, 4: 331, 5: 375}   # rows visible without scrolling
NAME = {1: '체력', 2: '체력', 3: '공격력', 4: '공격력', 5: '방어력', 6: '방어력', 8: '공격속도', 9: '치명확률',
        10: '치명피해', 11: '효과저항', 12: '효과적중'}
PCT = {2, 4, 6, 9, 10, 11, 12}
import os
WEIGHTS = json.loads(os.environ.get('RUNE_WEIGHTS', '{"공격속도": 2, "체력": 1, "효과적중": 0.6, "효과저항": 0.5, "방어력": 0.5, "공격력": 0.5, "치명확률": 0.5, "치명피해": 0.3}'))


PLUS15 = np.load(S / 'plus15.npy')[4:-4, 4:-4]


class OffScreen(Exception):
    pass


def gold(im, x0, y0, x1, y1):
    a = np.asarray(im.resize((1000, 562))).astype(int)[y0:y1, x0:x1]
    return float(((a[..., 0] > 170) & (a[..., 1] > 120) & (a[..., 2] < 90)).mean())


def popup_open(im): return gold(im, 880, 128, 980, 165) > .15


def require_rune_screen():
    """Stop at once unless the rune-management screen (gold 변경 적용 button) is showing."""
    im = cap()
    if gold(im, 150, 500, 290, 540) < .3:
        raise OffScreen('not on rune management screen')
    return im


def close_popup():
    im = cap()
    if popup_open(im):
        tap(973, 27, 1.0)
    require_rune_screen()


def slot_on(im, s):
    x, y = SLOT_POS[s]; px = np.asarray(im.crop((round((x - 6) * 1.92), round((y - 6) * 1.92), round((x + 6) * 1.92), round((y + 6) * 1.92)))).astype(int)
    return float(((px[..., 0] > 190) & (px[..., 1] > 120) & (px[..., 2] < 120)).mean()) > .3


def parse(text):
    found = []
    for line in text.split('|'):
        t = line.replace(' ', '').replace('%', '')
        for m in re.finditer(r'(공격속도|체력|공격력|방어력|치명확률|치명피해|효과저항|효과적중)[^0-9|]{0,3}(\d+)', t):
            found.append((m[1], int(m[2])))
    return found


def matches(found, target):
    want = [(NAME[t], v) for t, v in target['subs']]
    if target['prefix'][0]:
        want.append((NAME[target['prefix'][0]], target['prefix'][1]))
    pool = list(found)
    for name, v in want:
        # OCR sometimes reads the '%' as a trailing 0/o ('11%' -> 110)
        hit = next((f for f in pool if f[0] == name and (f[1] == v or (len(str(f[1])) == len(str(v)) + 1 and str(f[1]).startswith(str(v))))), None)
        if hit is None: return False
        pool.remove(hit)
    return True


def equip_slot(slot, target):
    close_popup()
    # 1. set
    tap(530, 70, 1.8); tap(*SET_POS[target['set']], 1.6)
    # 2. slot toggles: only `slot` on
    for _ in range(3):
        im = cap()
        wrong = [s for s in range(1, 7) if slot_on(im, s) != (s == slot)]
        if not wrong: break
        for s in wrong: tap(*SLOT_POS[s], .7)
        time.sleep(.6)
    # 3. main
    tap(800, 96, 1.8); tap(*MAIN_POS[target['main']], 1.6)
    # 4. detailed sub filter: reset, then the largest visible sub (not the main type)
    tap(952, 200, 1.5); tap(736, 444, 1.0)
    subs = [(t, v) for t, v in target['subs'] if t in DETAIL_ROW and t != target['main']]
    if subs:
        t, v = max(subs, key=lambda tv: (tv[0] == 8, tv[1]))
        y = DETAIL_ROW[t]
        tap(199, y, .8); tap(455, y, 1.2)
        adb('shell', 'input', 'keyevent', '67', '67', '67', '67', '67')
        adb('shell', 'input', 'text', str(v)); time.sleep(.6)
        tap(879, 18, 1.0)      # keyboard 완료
    tap(500, 472, 1.8)
    # 5. candidates: only tiles labelled +15 (user 11-24: '풀강되어있는 룬만')
    def plus15_tiles(gray):
        out = []
        for k in range(24):
            x, y = 477 + 66 * (k % 8), 345 + 65 * (k // 8)
            label = gray[round((y + 8) * 1.92):round((y + 28) * 1.92), round((x - 32) * 1.92):round((x - 2) * 1.92)]
            out.append(float(cv2.matchTemplate(label, PLUS15, cv2.TM_CCOEFF_NORMED).max()) >= .88)
        return out
    for _ in range(5):
        time.sleep(1.0); im = cap(); gray = np.asarray(im.convert('L')).astype(np.float32)
        ok15 = plus15_tiles(gray)
        if any(ok15): break
    seen = []
    for k in range(24):
        x, y = 477 + 66 * (k % 8), 345 + 65 * (k // 8)
        tile = np.asarray(im.crop((round((x - 28) * 1.92), round((y - 28) * 1.92), round((x + 28) * 1.92), round((y + 28) * 1.92))))
        if tile.std() < 18:
            break
        if not ok15[k]:
            continue
        require_rune_screen()
        tap(x, y, 1.4)
        if not popup_open(cap()):
            continue
        pop = cap().crop((round(575 * 1.92), 0, 1920, round(275 * 1.92)))
        found = parse('|'.join(l.get('text', '') for l in ocr_lines(pop)))
        if not matches(found, target):
            found2 = parse('|'.join(l.get('text', '') for l in ocr_lines(pop.resize((pop.width // 2, pop.height // 2)))))
            if matches(found2, target): found = found2
        if matches(found, target):
            log('  slot', slot, 'match at', x, y, found)
            if popup_open(cap()): tap(928, 145, 1.6)       # 임시 각인
            close_popup()
            return True
        log('  slot', slot, 'skip', x, y, found)
        seen.append((x, y, found))
    # Fallback: the planned rune is not listed (inventory changed since the export).
    # Best listed +15 rune by WEIGHTS, never slower than the planned one.
    want_spd = next((v for t, v in target['subs'] if t == 8), 0)
    def value(found):
        d = {}
        main_name = NAME[target['main']]
        for n, v in found:
            if n == main_name and v >= 40:    # the main stat line (42 / 63 / 160 / 2448)
                continue
            if n not in ('체력', '공격력', '방어력') and v >= 40:
                v //= 10                      # '%' read as a trailing digit
            d[n] = d.get(n, 0) + v
        spd = d.get('공격속도', 0)
        return spd, sum(WEIGHTS.get(n, 0) * v for n, v in d.items() if v < 100)
    good = [(value(f), x, y, f) for x, y, f in seen if value(f)[0] >= want_spd]
    if good:
        (spd, sc), x, y, f = max(good, key=lambda g: g[0][1])
        close_popup(); tap(x, y, 1.4)
        if popup_open(cap()): tap(928, 145, 1.6)
        close_popup()
        log('  slot', slot, 'FALLBACK at', x, y, f)
        return True
    close_popup()
    log('  slot', slot, 'NOT FOUND', target)
    return False


def main():
    mid = sys.argv[1]
    targets = json.load(open(S / 'targets.json'))[mid]
    slots = [int(s) for s in sys.argv[2].split(',')] if len(sys.argv) > 2 and sys.argv[2][0].isdigit() else range(1, 7)
    ok = {}
    for s in slots:
        ok[s] = equip_slot(s, targets[str(s)])
    log('result', ok)
    if '--apply' in sys.argv and all(ok.values()):
        tap(220, 520, 2.0); tap(412, 339, 3.0)
        log('applied')


if __name__ == '__main__':
    main()
