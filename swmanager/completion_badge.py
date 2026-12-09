"""Glowing left-edge 'repeat battle complete' icon (crossed swords in an orange ring).

User 2026-11-13: the icon appears on the World Arena lobby, the Arena screens
and Trial of Ascension screens when a background repeat battle has finished.
Whenever it is visible between battles it is pressed and the battle settled.

Positions (1000x562): Arena/Tower y~135-151, old RTA lobby y~218, RTA lobby
with the 'SWC2026' banner y~299. A masked match ignores the animated art
behind the round icon (present .83-.98, absent <= .77).
"""
from pathlib import Path
import numpy as np
from PIL import Image

ROI = (5, 30, 90, 420)
THRESHOLD = .80
_TEMPLATE = None


def _template():
    global _TEMPLATE
    if _TEMPLATE is None:
        path = Path(__file__).resolve().parents[1] / 'profiles/templates/world_arena/lobby_dungeon_badge.png'
        if not path.exists():
            _TEMPLATE = False
        else:
            t = np.asarray(Image.open(path).convert('RGB'), np.float32); h, w = t.shape[:2]
            yy, xx = np.mgrid[:h, :w]; r = min(h, w) / 2 - 1.5
            m = (((yy - (h - 1) / 2) ** 2 + (xx - (w - 1) / 2) ** 2) <= r * r).astype(np.float32)
            _TEMPLATE = (t, np.repeat(m[..., None], 3, 2))
    return _TEMPLATE


def locate(normalized, roi=ROI):
    """(x, y, w, h) of the icon in a 1000x562 frame (PIL image or RGB array), else None."""
    import cv2
    found = _template()
    if not found:
        return None
    t, mask = found; h, w = t.shape[:2]
    left, top, right, bottom = roi
    frame = normalized if isinstance(normalized, np.ndarray) else np.asarray(normalized.convert('RGB'))
    region = np.asarray(frame[top:bottom, left:right], np.float32)
    if region.shape[0] < h or region.shape[1] < w:
        return None
    _, _, (x, y), _ = cv2.minMaxLoc(cv2.matchTemplate(region, t, cv2.TM_SQDIFF, mask=mask))
    actual = region[y:y + h, x:x + w]
    score = 1 - float((np.abs(actual - t) * mask).sum() / mask.sum()) / 255
    return (left + x, top + y, w, h) if score >= THRESHOLD else None


def center(normalized, roi=ROI):
    box = locate(normalized, roi)
    return None if box is None else [box[0] + box[2] // 2, box[1] + box[3] // 2]
