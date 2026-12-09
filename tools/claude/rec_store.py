"""Shared storage helpers for replay recordings (2026-11-30 21:40, user: 디렉터리 용량이 왜 큰지 — 녹화면 2단계 압축,
7일 지나면 자동 삭제).

A skill banner used to be saved as the full 1920x1080 frame (PNG, ~2.6 MB; 86.6 GB for 31,885 banners). Only the
banner strip is read (icon left of the text, OCR of the text box), so it is kept as a crop (~130 KB) and the
original frame size and offset go to crops.json in the recording folder. load_banner() pastes the crop back onto a
black canvas of the original size, so every coordinate (1000-px banner boxes) works unchanged. Recordings packed
into <key>.zip (storage_maintenance stage 2) are read from the zip.
"""
import io
import json
import zipfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
REC = ROOT / 'qa-native/replay-rec'


def banner_crop_box(size, box):
    """Pixel crop around a 1000-px banner box: icon (90 px left of the text) and OCR margins included."""
    w, h = size
    s = w / 1000.0
    x, y, bw, bh = box
    # 2026-12-02 design 34 §7.4-6: +20 px cut banners caught mid-animation ('금고아(패시', '불타는 영') -> OCR failed.
    # Keep 220 px right of the box (names reach ~250 px wide at 1000 px).
    return (max(0, int((x - 100) * s)), max(0, int((y - 30) * s)),
            min(w, int((x + bw + 220) * s)), min(h, int((y + bh + 30) * s)))


def save_banner(folder, name, image, box):
    """Save only the banner strip of a full frame; record its place in crops.json."""
    folder = Path(folder)
    im = image if isinstance(image, Image.Image) else Image.fromarray(image)
    c = banner_crop_box(im.size, box)
    im.crop(c).save(folder / name, optimize=True)
    path = folder / 'crops.json'
    data = json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
    data[name] = {'offset': [c[0], c[1]], 'size': list(im.size)}
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data), encoding='utf8')
    tmp.replace(path)


def _read(key, name):
    folder = REC / key
    if (folder / name).exists():
        return (folder / name).read_bytes()
    z = REC / (key + '.zip')
    if z.exists():
        with zipfile.ZipFile(z) as zf:
            return zf.read(name)
    raise FileNotFoundError(str(folder / name))


def crops(key):
    try:
        return json.loads(_read(key, 'crops.json').decode('utf8'))
    except (FileNotFoundError, KeyError, ValueError):
        return {}


def load_banner(key, name, _cache={}):
    """Full-size banner frame (a crop is pasted back at its original place)."""
    im = Image.open(io.BytesIO(_read(key, name)))
    if _cache.get('key') != key:
        _cache.clear(); _cache['key'] = key; _cache['crops'] = crops(key)
    c = _cache['crops'].get(name)
    if not c:
        return im
    canvas = Image.new(im.mode if im.mode in ('RGB', 'RGBA', 'L') else 'RGB', tuple(c['size']))
    canvas.paste(im, tuple(c['offset']))
    return canvas


def load_frame(key, name):
    return Image.open(io.BytesIO(_read(key, name)))
