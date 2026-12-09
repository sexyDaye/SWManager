"""How long an unrecognized frame may persist before the worker pauses.

2026-11-11 QA (all accounts): 15 s of 'unknown' paused accounts that were only
watching a battle scene (the gear / x3 / SPACE controls at the bottom left,
#7 account1 18:40, #14 account3 21:12, two arena timeouts) or a blank loading
frame (#6 account3 17:57, white screen). Neither is a screen to act on, so the
worker keeps observing (no input) for longer before it stops.
"""
from pathlib import Path

import cv2
import numpy as np

from .framecache import normalized

BATTLE_VIEW_SECONDS = 300
BLANK_SECONDS = 60
_BOX = (12, 497, 205, 552)          # normalized 1000x562
_TEMPLATE = None


def _light(a):
    return ((a.min(2) > 200) & (a.max(2) - a.min(2) < 60)).astype(np.float32)


def _template(profile_dir):
    global _TEMPLATE
    if _TEMPLATE is None:
        from PIL import Image
        path = Path(profile_dir) / 'templates/live/battle_view_controls.png'
        _TEMPLATE = _light(np.asarray(Image.open(path).convert('RGB'), dtype=np.float32)) if path.exists() else False
    return _TEMPLATE


def battle_view(image, profile_dir):
    needle = _template(profile_dir)
    if needle is False or image is None:
        return False
    im = normalized(image if image.mode == 'RGB' else image.convert('RGB'))
    x1, y1, x2, y2 = _BOX
    region = _light(np.asarray(im.crop((x1 - 8, y1 - 8, x2 + 8, min(562, y2 + 8))), dtype=np.float32))
    h, w = needle.shape
    if region.shape[0] < h or region.shape[1] < w:
        return False
    _, _, (x, y), _ = cv2.minMaxLoc(cv2.matchTemplate(region, needle, cv2.TM_SQDIFF))
    actual = region[y:y + h, x:x + w]
    return np.logical_and(actual, needle).sum() / max(1, np.logical_or(actual, needle).sum()) >= .85


def blank(image):
    if image is None:
        return False
    im = normalized(image if image.mode == 'RGB' else image.convert('RGB'))
    return float(np.asarray(im.resize((100, 56)), dtype=np.float32).std()) < 6


def grace(image, profile_dir, default):
    """Seconds an unknown frame may last before pausing."""
    try:
        if battle_view(image, profile_dir):
            return max(default, BATTLE_VIEW_SECONDS)
        if blank(image):
            return max(default, BLANK_SECONDS)
    except Exception:
        pass
    return default
