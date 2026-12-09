from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from .numeric import _read_text


@lru_cache(maxsize=4)
def _icon(profile_dir, overlay=False):
    directory = Path(profile_dir) / 'templates/dungeon'
    icons = []
    names = ('ameria_overlay_icon_1.png','ameria_overlay_icon_2.png') if overlay else ('ameria_repeat_icon.png','ameria_result_icon.png')
    for name in names:
        path = directory / name
        if path.is_file():
            with Image.open(path) as image:
                icons.append(np.asarray(image.convert('RGB'), dtype=np.int16))
    return icons


@lru_cache(maxsize=4)
def _digit_samples(profile_dir, name='ameria_digits'):
    path = Path(profile_dir) / 'templates/dungeon' / (name + '.npz')
    if not path.is_file():
        return {}
    with np.load(path, allow_pickle=False) as samples:
        return {key: samples[key] for key in samples.files}


@lru_cache(maxsize=4)
def _shortage_icon(profile_dir):
    path = Path(profile_dir) / 'templates/dungeon/ameria_shortage_icon.png'
    if path.is_file():
        with Image.open(path) as image:
            return np.asarray(image.convert('RGB'), dtype=np.int16)
    return None


def read_shortage_remaining(image, profile_dir):
    frame = image.convert('RGB').resize((1920, 1080), Image.Resampling.LANCZOS)
    template = _shortage_icon(profile_dir)
    actual = np.asarray(frame.crop((1540,21,1582,56)), dtype=np.int16)
    if template is None or np.abs(actual - template).mean() > 8:
        return None
    bank = _digit_samples(profile_dir, 'ameria_shortage_digits')
    if not bank:
        return None
    # The Kairos panel covers the bottom of the counter in this layout.
    red, green, blue = np.asarray(frame.crop((1534,62,1587,80)), dtype=np.int16).transpose(2, 0, 1)
    readings = []
    for minimum in (55, 60, 65, 70):
        mask = (green > minimum) & (blue > minimum - 10) & (green-red > 20) & (blue-red > 18)
        digits = _read_text(Image.fromarray(mask.astype(np.uint8) * 255),
                            bank, .5, digit_minimum=.8, margin=.1)
        if digits and digits.isdecimal() and 0 <= int(digits) <= 500:
            readings.append(int(digits))
    if len(readings) >= 3 and len(set(readings)) == 1:
        return readings[0]
    return None


def read_remaining(image, digit_bank, profile_dir):
    """Read the cyan counter only under the verified repeat battle icon."""
    if not digit_bank:
        return None
    frame = image.convert('RGB').resize((1920, 1080), Image.Resampling.LANCZOS)
    samples = _digit_samples(profile_dir)
    digit_bank = {key: np.concatenate((value, samples[key])) if key in samples else value
                  for key, value in digit_bank.items()}
    detected = []
    for overlay, icon_box, count_box in (
            (False, (779,230,821,265), (775,270,826,291)),
            (True, (1540,21,1582,56), (1534,62,1587,86))):
        icons = _icon(profile_dir, overlay)
        actual = np.asarray(frame.crop(icon_box), dtype=np.int16)
        if not icons or min(np.abs(actual - variant).mean() for variant in icons) > 11:
            continue
        red, green, blue = np.asarray(frame.crop(count_box), dtype=np.int16).transpose(2, 0, 1)
        readings = []
        for minimum in (100, 110, 120, 130, 140):
            mask = (green > minimum) & (blue > minimum - 10) & (green-red > 35) & (blue-red > 30)
            digits = _read_text(Image.fromarray(mask.astype(np.uint8) * 255),
                                digit_bank, .5, digit_minimum=.67, margin=.075)
            if digits and digits.isdecimal() and 0 <= int(digits) <= 500:
                readings.append(int(digits))
        if len(readings) >= 2 and len(set(readings)) == 1:
            detected.append(readings[0])
    if detected and len(set(detected)) == 1:
        return detected[0]
    return None


def read_display_remaining(image, digit_bank, profile_dir):
    """Display only (2026-11-11 user): the counter is on every repeat window
    and on the village resource bar, not only in 용던 하드. Never used for
    recharge authorization; that path keeps read_remaining's dragon gate.

    The village icon pulses, so its fixed templates fail there; accept the
    undimmed bar icon by its blue disc and read the same cyan digits.
    """
    value = read_remaining(image, digit_bank, profile_dir)
    if value is not None or not digit_bank:
        return value
    frame = image.convert('RGB').resize((1920, 1080), Image.Resampling.LANCZOS)
    red, green, blue = np.asarray(frame.crop((1540,21,1582,56)), dtype=np.int16).transpose(2, 0, 1)
    if float(((blue > 150) & (blue > red + 60) & (blue > green + 15)).mean()) < .5:
        return None
    samples = _digit_samples(profile_dir)
    display_samples = _digit_samples(profile_dir, 'ameria_display_digits')
    # Village glyph variants are telemetry only. Keep read_remaining's purchase
    # authorization bank and confidence thresholds unchanged.
    bank = {key: np.concatenate([v] + [s[key] for s in (samples, display_samples) if key in s])
            for key, v in digit_bank.items()}
    red, green, blue = np.asarray(frame.crop((1534,62,1587,86)), dtype=np.int16).transpose(2, 0, 1)
    readings = []
    for minimum in (100, 110, 120, 130, 140):
        mask = (green > minimum) & (blue > minimum - 10) & (green-red > 35) & (blue-red > 30)
        digits = _read_text(Image.fromarray(mask.astype(np.uint8) * 255), bank, .5, digit_minimum=.67, margin=.075)
        if digits and digits.isdecimal() and 0 <= int(digits) <= 500:
            readings.append(int(digits))
    return readings[0] if len(readings) >= 2 and len(set(readings)) == 1 else None
