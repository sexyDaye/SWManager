"""Collect skin (형상 변환) portraits of World Arena focus monsters (design 25 §16, K3; 2026-11-25).

User: "상대방 몬스터들이 형상변환 되어있을수도있는데 그거 고려해서 잘 인식하도록 설계해야해요".
Account2 (옥절). The list is walked like collect_skills.py on the awakened forms; for a focus monster
(World Arena pick rate >= 1% + favorites; collab twins told apart by name) whose detail popup has the
'형상 변환' button, the button opens the skin store on its 컬렉션 tab with THAT monster's grid tile
highlighted (bright border, ~150 vs ~65). The tile is the skin portrait the draft shows -> saved as
data-reference/portrait-skins/<cid>@skin1.png, then the store is closed with its X.
Only one portrait per monster is reachable here (the preview arrows change the 3D model, not the
tile); further skins are learned from real drafts (K4, data-reference/portrait-seen/).
NEVER touched in the store: '잠금해제' (unlock, crystals), '구매하기', '형상 아이템', '보관함'.
Taps: popup '형상 변환' (275,212), store X (933,37), list '>' — nothing else.
Usage: collect_skins.py [Fire Water ...]
"""
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_skills as cs  # noqa: E402
from collect_skills import ROOT, cap, crop, ocr_lines, tap  # noqa: E402
from collect_usage import pick, targets  # noqa: E402

OUT = ROOT / 'data-reference/portrait-skins'
SKIN_BUTTON = (275, 212)
STORE_X = (933, 37)
GRID_X = (122, 205, 288, 370, 452)
GRID_Y = (158, 240, 322, 405)


def has_skin_button(im):
    text = ''.join(l['text'] for l in ocr_lines(crop(im, (200, 195, 350, 230)).resize((300, 70)))).replace(' ', '')
    return '형상' in text or '변환' in text


def store_open(im):
    head = ''.join(l['text'] for l in ocr_lines(crop(im, (380, 10, 640, 55)))).replace(' ', '')
    return '형상변환' in head


def highlighted(im):
    """(x, y) centre of the highlighted grid tile (1000 scale) or None."""
    a = np.asarray(im.resize((1000, 562))).astype(int)
    best = None
    for y in GRID_Y:
        for x in GRID_X:
            ring = np.concatenate([a[y - 38:y - 35, x - 38:x + 38].reshape(-1, 3), a[y + 35:y + 38, x - 38:x + 38].reshape(-1, 3),
                                   a[y - 38:y + 38, x - 38:x - 35].reshape(-1, 3), a[y - 38:y + 38, x + 35:x + 38].reshape(-1, 3)])
            v = ring.mean()
            if best is None or v > best[0]:
                best = (v, x, y)
    return (best[1], best[2]) if best and best[0] > 110 else None


def grab(cid, name):
    tap(*SKIN_BUTTON)
    time.sleep(2.6)
    im = cap()
    if not store_open(im):
        print('store did not open', cid, name, flush=True)
        return False
    xy = highlighted(im)
    if xy:
        x, y = xy
        OUT.mkdir(parents=True, exist_ok=True)
        crop(im, (x - 36, y - 36, x + 36, y + 36)).save(OUT / ('%s@skin1.png' % cid))
        print('skin', cid, name, flush=True)
    else:
        print('no highlighted tile', cid, name, flush=True)
    tap(*STORE_X)
    time.sleep(2.0)
    return True


def walk(tset, n=400):
    prev = None
    for _ in range(n):
        im = cap()
        if cs.has_toggle(im) and not cs.awakened(im):
            tap(766, 130)
            time.sleep(2.2)
            im = cap()
        head = ocr_lines(crop(im, (300, 38, 700, 88)).resize((800, 100)))
        raw = ' '.join(l['text'] for l in head)
        if '호문' in raw or '진화' in raw or '스킬 정보' in raw:
            print('homunculus - stop', raw, flush=True)
            break
        name = cs.clean_name(head)
        el = cs.element(im)
        st = tuple(cs.stats(im, el))
        if (name, st) == prev:
            print('end of list', name, flush=True)
            break
        prev = (name, st)
        c = pick(tset.get((el, st)) or [], name)
        if c and c['focus'] and c['awaken'] == 1 and not (OUT / ('%s@skin1.png' % c['cid'])).exists():
            if has_skin_button(im):
                grab(c['cid'], name)
        tap(*cs.NEXT)
        time.sleep(1.8)


if __name__ == '__main__':
    tset = targets()
    for el in sys.argv[1:] or ['Fire', 'Water', 'Wind', 'Light', 'Dark']:
        cs.open_first(el)
        print('== %s skin pass' % el, flush=True)
        walk(tset)
