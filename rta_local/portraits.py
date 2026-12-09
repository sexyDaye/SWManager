"""Opponent portrait recognition over every monster, skins included (design 25 §16, K2; 2026-11-25).

User: "상대방 몬스터들이 형상변환 되어있을수도있는데 그거 고려해서 잘 인식하도록 설계해야해요".
Before this, draft opponents were only matched against OUR 38 pool portraits, so anything else (and
any skin) stayed unknown. Database data-reference/portrait-db.json:
  {"entries": {key: {"cid": "<com2us id>", "source": "swarfarm|skin|seen", "path": "<file>"}}}
  key "<cid>" (official awakened icon), "<cid>@skin<n>" (in-game 형상 변환 portrait),
  "<cid>@seen<n>" (a real draft portrait confirmed later). The answer is always the base cid.
Method (measured on our 38 pool portraits, game crops with known ids: 37/38 top-1, the miss is
Beelzebub vs its collab twin with the identical picture): the game tile has stars on top and level
badges at the bottom, so only its face band (rows 22-64, cols 20-80 of 100 px) is searched inside
each template at 4 scales (90-120 px). Speed: a 32 px single-scale pass keeps the 40 best templates,
then the full search runs on those; near-ties (elemental variants share the drawing) are decided by
the mean colour of the matched face. Per cid the best of its templates counts (skins never compete
with their own monster); identical pictures of different ids are reported as ties.
"""
from functools import lru_cache
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / 'data-reference/portrait-db.json'
FACE = (22, 64, 20, 80)          # rows, cols of the game tile (100 px) used as the search patch
SCALES = (90, 100, 110, 120)
COARSE_KEEP = 40


def _img(src, size):
    if not isinstance(src, Image.Image):
        src = Image.fromarray(np.asarray(src).astype(np.uint8))
    return cv2.GaussianBlur(np.asarray(src.convert('RGB').resize((size, size), Image.BILINEAR), np.float32), (3, 3), 0)


CACHE = ROOT / 'data-runtime/portrait-cache.npz'


def _entries():
    try:
        return json.loads(DB.read_text(encoding='utf8')).get('entries', {})
    except (OSError, ValueError):
        return {}


def build_cache():
    """All templates as one uint8 array (100 px) -> loads in a fraction of a second instead of
    opening 1,300 PNG files (that delayed the first draft frame past the 0.75 s frame age)."""
    keys, cids, imgs = [], [], []
    for key, e in _entries().items():
        path = ROOT / e['path']
        if path.exists():
            keys.append(key)
            cids.append(str(e['cid']))
            imgs.append(np.asarray(Image.open(path).convert('RGB').resize((100, 100), Image.BILINEAR), np.uint8))
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    np.savez(CACHE, keys=np.array(keys), cids=np.array(cids), imgs=np.stack(imgs) if imgs else np.zeros((0, 100, 100, 3), np.uint8))
    return CACHE


@lru_cache(maxsize=1)
def database():
    if not DB.exists():
        return []
    if not CACHE.exists() or CACHE.stat().st_mtime < DB.stat().st_mtime:
        build_cache()
    data = np.load(CACHE)
    out = []
    for key, cid, raw in zip(data['keys'], data['cids'], data['imgs']):
        full = cv2.GaussianBlur(raw.astype(np.float32), (3, 3), 0)
        out.append({'key': str(key), 'cid': str(cid), 'scales': [cv2.resize(full, (s, s)) for s in SCALES],
                    'coarse': cv2.resize(full, (32, 32))})
    return out


def _patch(portrait):
    g = _img(portrait, 100)
    r1, r2, c1, c2 = FACE
    return g[r1:r2, c1:c2]


def scores(portrait, candidates=None, keep=COARSE_KEEP):
    """[(score, cid, key, colour_error)] best per cid, highest first."""
    patch = _patch(portrait)
    small = cv2.resize(patch, (max(4, patch.shape[1] * 32 // 100), max(4, patch.shape[0] * 32 // 100)))
    rows = [d for d in database() if candidates is None or d['cid'] in candidates]
    coarse = sorted(rows, key=lambda d: -float(cv2.minMaxLoc(cv2.matchTemplate(d['coarse'], small, cv2.TM_CCOEFF_NORMED))[1]))
    best = {}
    for d in coarse[:keep]:
        top = (-1.0, None, None)
        for a in d['scales']:
            _, v, _, xy = cv2.minMaxLoc(cv2.matchTemplate(a, patch, cv2.TM_CCOEFF_NORMED))
            if v > top[0]:
                top = (float(v), a, xy)
        v, a, (x, y) = top
        region = a[y:y + patch.shape[0], x:x + patch.shape[1]]
        hue = float(np.minimum(_hue(patch), _hue(region)).sum())       # 1 = same colours
        if d['cid'] not in best or v > best[d['cid']][0]:
            best[d['cid']] = (round(v, 4), d['cid'], d['key'], round(hue, 4))
    return sorted(best.values(), reverse=True)


def _hue(a):
    """Saturation-weighted hue histogram: elemental variants share the drawing, not the colours
    (스타크 풍 .979 vs 화 .853; 바네사 .965 vs .394 on the real tiles)."""
    hsv = cv2.cvtColor(np.clip(a, 0, 255).astype(np.uint8), cv2.COLOR_RGB2HSV)
    h = np.histogram(hsv[..., 0], bins=18, range=(0, 180), weights=(hsv[..., 1] / 255.0) * (hsv[..., 2] > 40))[0]
    return h / max(1e-6, h.sum())


@lru_cache(maxsize=1)
def _picks():
    import sys
    sys.path.insert(0, str(ROOT / 'tools'))
    try:
        from build_meta_stats import parse_packed
        raw = (ROOT / 'data-reference/lucksack-s39-p23/packed.txt').read_text(encoding='utf8')
        return {k: v['pick_rate'] for k, v in parse_packed(raw)['summary'].items()}
    except Exception:
        return {}


def identify(portrait, candidates=None, min_score=None, min_margin=None):
    """Base cid of an opponent portrait, or None when not clearly the best. Near-ties (within the
    margin) are broken by colour when one candidate's face colour is clearly closer."""
    from rta_local.weights import w
    min_score = w('portrait.min_score', 0.75) if min_score is None else min_score
    min_margin = w('portrait.min_margin', 0.02) if min_margin is None else min_margin
    ranked = scores(portrait, candidates)
    if not ranked or ranked[0][0] < min_score:
        return None
    best, rule = resolve(ranked, min_margin)
    if best and rule == 'twin':
        # 2026-12-04 (design 34 §7.13 D1 follow-up): the pick-rate twin rule only for identical icons, as popup_pick does.
        # DB self-scan (qa-native/twin-live-20261204): 1 of 2,618 reads fired it on different pictures — icon 30615 was
        # answered 30614 (pair 30612/30614); the 12-03 이노스케 water→wind popup case is the same rule.
        close = sorted([r for r in ranked if ranked[0][0] - r[0] < min_margin], key=lambda r: -r[3])
        if len(close) >= 2 and not same_picture(close[0][1], close[1][1]):
            return None
    return best[1] if best else None


def resolve(ranked, min_margin=None):
    """identify()'s near-tie rule on a scores() list -> (entry, rule); entry None when ambiguous.
    rule: 'clear' (one candidate within the margin) / 'hue' (colour decides: elemental variants share the drawing)
    / 'twin' (identical pictures: the one picked in World Arena) / 'ambiguous' / 'none'.
    2026-12-03 (design 34 §7.13 A1): the replay readers (tools/claude/replay_watch.py, replay_drafts.py) took scores()[0]
    only — collab elemental variants were misread in the replay draft data (슈타르크 불 for 풍, 예니퍼 풍 for 불 …) and
    picture twins could get another cid than the live reader. They now share this rule."""
    from rta_local.weights import w
    if not ranked:
        return None, 'none'
    min_margin = w('portrait.min_margin', 0.02) if min_margin is None else min_margin
    close = [r for r in ranked if ranked[0][0] - r[0] < min_margin]
    if len(close) == 1:
        return close[0], 'clear'
    by_hue = sorted(close, key=lambda r: -r[3])
    if by_hue[0][3] - by_hue[1][3] >= w('portrait.hue_margin', 0.01):
        return by_hue[0], 'hue'
    if abs(by_hue[0][0] - by_hue[1][0]) < 1e-3 and abs(by_hue[0][3] - by_hue[1][3]) < 1e-3:
        # Identical pictures (collab twins: Beelzebub 23115 / 23215): the one picked in World Arena.
        return max(by_hue[:2], key=lambda r: _picks().get(r[1], 0.0)), 'twin'
    return None, 'ambiguous'


# 2026-12-03 15:5x (design 34 §7.13 A6, user "데이터 분석이나 처리가 이상하면 절대 안 돼"): every monster's elemental
# variants share one drawing; collab variants (노바라, 슈타르크, 젠이츠, 메구미 …) even share the face and differ only in
# background and clothes, so the face band ties and its hue cannot split them (eye check of 22 replay-popup tiles where the
# readers disagreed: scores()[0] wrong 8, resolve() wrong or undecided 19, the whole-tile colour layout below 21/21).
# Used for the replay info popup only (tools/claude/replay_watch.py, replay_drafts.py, tools/ml/replay_reread.py);
# identify() (live draft) is unchanged until checked on live draft frames.
TILE_GRID = 4
_TILE_MASK = np.ones((TILE_GRID, TILE_GRID), bool)
_TILE_MASK[3, 0] = _TILE_MASK[3, 1] = _TILE_MASK[2, 0] = False     # leader 'L' badge corner (bottom-left), red
TILE_MARGIN = 0.3
BAN_SAT = 32          # replay_watch.read_side: a banned tile is drawn darkened (mean channel spread < 32) — its colours
                      # say nothing about the element (12-03 16:0x: 12 of 15 tile 'fixes' in a first re-read were such tiles)


def _grid(rgb):
    lab = cv2.cvtColor(cv2.GaussianBlur(np.asarray(rgb).astype(np.uint8), (5, 5), 0), cv2.COLOR_RGB2LAB).astype(float)
    return cv2.resize(lab, (TILE_GRID, TILE_GRID), interpolation=cv2.INTER_AREA)


@lru_cache(maxsize=1)
def _raw_index():
    if not CACHE.exists():
        database()
    data = np.load(CACHE)
    return {str(k): i for i, k in enumerate(data['keys'])}, data['imgs']


@lru_cache(maxsize=4096)
def _template_grid(key):
    idx, imgs = _raw_index()
    if key not in idx:
        return None
    return _grid(imgs[idx[key]][8:92, 8:92])


def same_picture(a, b, tol=1.0):
    """True when two cids' icons are the same picture (collab twins 23215/23115, 23211/23111: mean |diff| 0.0).
    12-03 18:4x (design 34 §7.13): resolve()'s 'twin' rule (score and face colour within 0.001) also fired on 이노스케
    water/wind (32111/32113) — the boar mask makes the face band nearly equal (3.0) but the icons differ (18.0) — and the
    popular element was written for a water tile."""
    idx, imgs = _raw_index()
    a, b = str(a), str(b)
    if a not in idx or b not in idx:
        return False
    return float(np.abs(imgs[idx[a]].astype(int) - imgs[idx[b]].astype(int)).mean()) < tol


def tile_distance(tile, key):
    """Mean Lab distance of the tile's inner 80 % (4x4 cells, badge corner masked) to a template's colour layout."""
    t = _template_grid(key)
    if t is None:
        return None
    h, w_ = tile.shape[:2]
    g = _grid(np.asarray(tile)[int(h * .1):int(h * .9), int(w_ * .1):int(w_ * .9)])
    return float(np.abs(g - t)[_TILE_MASK].mean())


def popup_pick(tile, ranked, min_margin=None):
    """Replay info popup tile (80 px at 1920x1080) + its scores() list -> (entry, rule).
    The near-tie candidates of the top's family (same cid but the element digit) are decided by tile_distance()
    when the closest is ahead by TILE_MARGIN ('tile'); otherwise — and always for a darkened (banned) tile —
    resolve() (clear / hue / twin / ambiguous); 'twin' only for identical icons (same_picture, 12-03 18:4x), else ambiguous."""
    from rta_local.weights import w
    if not ranked:
        return None, 'none'
    margin = w('portrait.min_margin', 0.02) if min_margin is None else min_margin
    top = ranked[0]
    fam = [r for r in ranked if top[0] - r[0] < margin and str(r[1])[:-1] == str(top[1])[:-1]]
    a = np.asarray(tile)
    banned = a.ndim == 3 and float((a.max(2).astype(int) - a.min(2)).mean()) < BAN_SAT
    if len(fam) >= 2 and not banned:
        d = sorted((tile_distance(tile, r[2]), i, r) for i, r in enumerate(fam) if tile_distance(tile, r[2]) is not None)
        if len(d) >= 2 and d[1][0] - d[0][0] >= w('portrait.tile_margin', TILE_MARGIN):
            return d[0][2], 'tile'
    best, rule = resolve(ranked, min_margin)
    if rule == 'twin':
        # resolve() picked between the two closest-coloured near-ties; only identical pictures may follow the pick rate
        close = sorted([r for r in ranked if top[0] - r[0] < margin], key=lambda r: -r[3])
        if not same_picture(close[0][1], close[1][1]):
            return None, 'ambiguous'
    return best, rule
