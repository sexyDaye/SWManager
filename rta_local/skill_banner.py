"""Skill-name banner reader (design 25 R1/R3; 2026-11-25).

When a monster uses a skill the game draws its icon and the Korean skill name in large white
outlined letters next to the caster (seen live 2026-11-25 22:10: '토끼의 민첩함'). Reading it on
enemy turns tells which enemy skill was used -> that skill's cooldown starts (threat drops, then
rises turn by turn); the banner's position tells which enemy cast it, which also identifies an
enemy the element rule could not name (R3).

find(image)  -> [(x, y, w, h)] candidate banner text boxes at 1000x562 (cheap pixel test)
read(image, box) -> OCR text of one box
match(text, names) -> best (key, score) among {key: korean skill name}, None below 0.72
"""
import difflib
import re

import cv2
import numpy as np
from PIL import Image


def _norm(t):
    return re.sub(r'[\s\W_]+', '', t or '')


def find(image):
    """White, dark-outlined, large letters in a horizontal run = a skill banner."""
    return find_array(np.asarray(image.convert('RGB').resize((1000, 562))).astype(np.int16))


def find_array(im):
    """find() on a 1000x562 RGB array (design 29 B: the fast watcher resizes with cv2 once).
    2026-11-26: the white mask uses cv2 per-channel min/max (numpy .min(2)/.max(2) took ~28 ms of ~50 ms);
    a frame with almost no white letter pixels returns at once (most frames carry no banner)."""
    u8 = im if im.dtype == np.uint8 else np.clip(im, 0, 255).astype(np.uint8)
    r, g, b = cv2.split(u8)
    mn = cv2.min(cv2.min(r, g), b)
    mx = cv2.max(cv2.max(r, g), b)
    white = ((mn > 228) & (cv2.subtract(mx, mn) < 30)).astype(np.uint8)
    white[:60] = 0                     # top bar / chat ticker
    white[480:] = 0                    # bottom controls
    if cv2.countNonZero(white) < 150:  # a banner word has well over 150 white pixels
        return []
    im = u8.astype(np.int16)
    grown = cv2.dilate(white, np.ones((3, 11), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(grown)
    boxes = []
    for x, y, w, h, area in stats[1:]:
        if 70 <= w <= 420 and 24 <= h <= 48 and w > 2.2 * h:      # banner words 27-35 px tall (live 11-26); HP tags ~20
            ink = white[y:y + h, x:x + w].mean()
            # The banner letters carry a thick dark outline (live: dark .20); chat text, HP digits
            # and bright effects do not (<= .03).
            dark = (im[y:y + h, x:x + w].max(2) < 70).mean()
            # 2026-11-26 live (옥절 dcc26142): the level badge '40' left of every HP bar has the same
            # white-on-dark look and kept the reader busy (real banners missed). A box with the HP
            # bar's green beside it (to 60 px right) is a badge: badges .12-.17, banners <= .06.
            near = im[max(0, y - 4):y + h + 4, x:x + w + 60]
            green = ((near[..., 1] > 95) & (near[..., 1] > near[..., 0] * 1.35) & (near[..., 2] < 120)).mean()
            if .08 <= ink <= .55 and dark >= .10 and green <= .10:
                boxes.append((int(x), int(y), int(w), int(h)))
    return boxes


def read(image, box):
    """OCR reads of one banner box: binarised white letters and the plain crop (the matcher keeps
    the best). The big font reads better scaled down."""
    # 2026-11-26 design 29 B: one persistent PowerShell (~10 ms per read) instead of one per image (~1 s).
    from rta_local.fast_ocr import ocr_lines
    x, y, w, h = box
    sx, sy = image.size[0] / 1000, image.size[1] / 562
    crop = image.crop((int((x - 4) * sx), int((y - 4) * sy), int((x + w + 4) * sx), int((y + h + 4) * sy)))
    reads = []
    a = np.asarray(crop.convert('RGB')).astype(np.int16)
    # 2026-11-26 15:05 (옥절 6cc1f64e '금단의 갈드르'): the old variants (white > 220 at 0.75/1.0x, plain at 0.5x)
    # all failed. White > 170 with letters ~82 px tall matched 0.84; grey and opened masks also matched. OCR is
    # ~10 ms now, so several variants run and best_match keeps the best dictionary hit.
    mn, mx = a.min(2), a.max(2)
    white = (mn > 170) & (mx - mn < 60)
    b170 = Image.fromarray(np.where(white, 0, 255).astype('uint8')).convert('RGB')
    opened = cv2.morphologyEx(white.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    o170 = Image.fromarray(np.where(opened > 0, 0, 255).astype('uint8')).convert('RGB')
    b220 = Image.fromarray(np.where(mn > 220, 0, 255).astype('uint8')).convert('RGB')
    gray = Image.fromarray(a.mean(2).astype('uint8')).convert('RGB')
    k = 82.0 / max(1, crop.height)          # letters ~82 px tall read best
    white_bg, dark_bg = (255, 255, 255), (0, 0, 0)
    for img, bg, scale in ((b170, white_bg, k), (o170, white_bg, k / 2), (gray, dark_bg, k / 2),
                           (b170, white_bg, k / 2), (b220, white_bg, k)):
        im = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
        pad = Image.new('RGB', (im.width + 40, im.height + 40), bg)
        pad.paste(im, (20, 20))
        text = ' '.join(l['text'] for l in ocr_lines(pad)).strip()
        if text:
            reads.append(text)
    return reads


def best_match(reads, names):
    hits = [m for m in (match(r, names) for r in reads) if m]
    return max(hits, key=lambda m: m[1]) if hits else None


def jamo(text):
    """Hangul syllables -> initial/medial/final letters (OCR errors usually change one letter of a
    syllable: '토' read as '타' still shares 'ㅌ'); other characters are dropped."""
    out = []
    for ch in text or '':
        code = ord(ch) - 0xAC00
        if 0 <= code < 11172:
            out += [chr(0x1100 + code // 588), chr(0x1161 + (code % 588) // 28)]
            if code % 28:
                out.append(chr(0x11A7 + code % 28))
    return ''.join(out)


def match(text, names, minimum=0.6, margin=0.08):
    """Best {key: Korean skill name} for an OCR read, compared letter by letter (jamo); only the
    drafted monsters' skills are candidates, so a clear winner is enough even for a rough read."""
    t = jamo(text)
    # 2026-11-26 live: '브 614 바' matched '분노해방' at 0.50 — reads with fewer than 2 Hangul
    # syllables or below 0.6 are not trusted (a wrong match would start a cooldown / identify).
    if len(t) < 4 or sum(1 for ch in text or '' if 0xAC00 <= ord(ch) < 0xAC00 + 11172) < 2:
        return None
    scored = sorted(((difflib.SequenceMatcher(None, t, jamo(n)).ratio(), key) for key, n in names.items() if n),
                    reverse=True)
    if not scored or scored[0][0] < minimum:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < margin:
        return None
    return scored[0][1], round(scored[0][0], 3)


# 2026-11-26 15:05 design 29 B: the banner's skill ICON (the square left of the name) is a fixed image per skill.
# On 옥절 6cc1f64e '금단의 갈드르' the right icon scored 0.78 against 0.36 for the next one even on a 1000 px JPEG,
# while OCR of the stylised font kept failing. Icons of the drafted monsters' skills are matched first; OCR is
# the fallback.
ICON_MIN, ICON_MARGIN = .60, .15
REPLAY_ICON_SIZES = tuple(range(38, 78, 4))   # 38..74 (design 26 2026-11-30 16:20)
_icon_cache = {}


def _catalog():
    if 'catalog' not in _icon_cache:
        import json
        from pathlib import Path
        root = Path(__file__).resolve().parents[1] / 'data-reference' / 'swarfarm'
        _icon_cache['catalog'] = json.loads((root / 'catalog.json').read_text(encoding='utf8'))
        _icon_cache['root'] = root / 'icons' / 'skills'
    return _icon_cache['catalog']


def _icon(filename, side):
    key = (filename, side)
    if key not in _icon_cache:
        path = _icon_cache['root'] / filename
        _icon_cache[key] = (cv2.resize(np.asarray(Image.open(path).convert('RGB')), (side, side), interpolation=cv2.INTER_AREA)
                            if path.exists() else None)
    return _icon_cache[key]


def icon_match(image, box, cids, sizes=(46, 50, 54, 58)):
    """('cid:slot', score) when one drafted skill icon clearly matches the square left of the banner text.

    sizes: icon side at the 1000 px scale. Live keeps the four default sizes (speed). 2026-11-30 16:20: replay
    banners animate, the icon is often larger (공략개시 0.81 at a wider size, < .60 at 46-58), so the replay
    analysis passes REPLAY_ICON_SIZES."""
    cat = _catalog()
    x, y, w, h = box
    sx = image.size[0] / 1000.0
    x1, y1 = max(0, int((x - 90) * sx)), max(0, int((y - 25) * sx))
    x2, y2 = int((x + 8) * sx), int((y + h + 25) * sx)
    crop = image.crop((x1, y1, x2, y2)).convert('RGB')
    # match at the 1000 px scale: full-resolution matching cost ~550 ms per banner
    region = np.asarray(crop.resize((max(1, int(crop.width / sx)), max(1, int(crop.height / sx))), Image.BILINEAR))
    sx = 1.0
    scores = {}
    for cid in cids:
        m = cat['monsters'].get(str(cid))
        if not m:
            continue
        for sid in m['skill_ids']:
            s = cat['skills'].get(str(sid)) or {}
            fn = s.get('icon_filename')
            if not fn:
                continue
            best = -1.0
            for side1000 in sizes:
                t = _icon(fn, max(8, int(side1000 * sx)))
                if t is None or t.shape[0] > region.shape[0] or t.shape[1] > region.shape[1]:
                    continue
                best = max(best, float(cv2.matchTemplate(region, t, cv2.TM_CCOEFF_NORMED).max()))
            key = '%s:%s' % (cid, s.get('slot'))
            scores[key] = max(scores.get(key, -1.0), best)
    if not scores:
        return None
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    top, second = ranked[0], (ranked[1][1] if len(ranked) > 1 else -1.0)
    if top[1] >= ICON_MIN and top[1] - second >= ICON_MARGIN:
        return top[0], round(top[1], 3)
    return None
