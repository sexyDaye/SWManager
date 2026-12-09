"""Per-frame cache of the shared 1000x562 LANCZOS frame (2026-11-11 speed).

Recognition, tap verification and several detectors each resized the same
captured frame to 1000x562 (~20 ms per resize). The result is a pure
function of the frame's pixels, so it is computed once per image object and
may be computed in the capture prefetch thread, off the critical path.

Entries are keyed by object identity and hold only a weak reference to the
frame, so a reused id() can never return another frame's pixels. Frames are
never modified in place after capture.
"""
import threading
import weakref

from PIL import Image

SIZE = (1000, 562)

# 2026-11-11 speed: independent village detectors run concurrently (OpenCV
# releases the GIL; the PC had ~2.4 of 16 cores busy). Pool tasks never submit
# to this pool themselves, so waiting on a result can never deadlock.
from concurrent.futures import ThreadPoolExecutor
POOL = ThreadPoolExecutor(max_workers=12, thread_name_prefix='vision')
_LOCK = threading.Lock()
_CACHE = {}
_LIMIT = 16


def normalized(image):
    """image.resize((1000, 562), LANCZOS) for an RGB frame, computed once."""
    if image.mode != 'RGB':
        return image.resize(SIZE, Image.Resampling.LANCZOS)   # uncached, as before
    key = id(image)
    with _LOCK:
        entry = _CACHE.get(key)
        if entry is not None and entry[0]() is image:
            return entry[1]
    result = image.resize(SIZE, Image.Resampling.LANCZOS)
    with _LOCK:
        for stale in [k for k, (ref, _) in _CACHE.items() if ref() is None]:
            del _CACHE[stale]
        if len(_CACHE) >= _LIMIT:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = (weakref.ref(image), result)
    return result


def normalized_rgb(image):
    """image.convert('RGB').resize((1000, 562), LANCZOS) with the same cache."""
    return normalized(image if image.mode == 'RGB' else image.convert('RGB'))
