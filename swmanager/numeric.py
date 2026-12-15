"""Local numeric glyph matching. Ambiguous readings never authorize purchases."""
import cv2
import numpy as np
import re


def _mask_data(image):
    a = np.asarray(image.convert('RGB'))
    low = a.min(2)
    return low, (a.max(2) - low) < 85, np.quantile(low, .97)


def glyphs(image, fraction=.9):
    low, achromatic, bright = _mask_data(image)
    mask = ((low > max(40, bright * fraction)) & achromatic).astype('uint8')
    return _components(mask)


def _components(mask):
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    components=[list(map(int,row)) for row in stats[1:]]
    # Anti-aliasing can split a diagonal slash into two disconnected halves.
    # Join vertically adjacent narrow fragments whose horizontal bounds overlap.
    for i in range(len(components)):
        if components[i] is None:continue
        for j in range(i+1,len(components)):
            if components[j] is None:continue
            x,y,w,h,area=components[i];xx,yy,ww,hh,aa=components[j]
            vertical_gap=max(y,yy)-min(y+h,yy+hh)
            if (0<=vertical_gap<=4 and max(x,xx)<min(x+w,xx+ww) and w<=h*.8 and ww<=hh*.8):
                left,top=min(x,xx),min(y,yy)
                components[i]=[left,top,max(x+w,xx+ww)-left,max(y+h,yy+hh)-top,area+aa]
                components[j]=None
    result = []
    for x, y, w, h, area in sorted((c for c in components if c is not None), key=lambda s:s[0]):
        if h < 6 or w < 2 or area < 5:
            continue
        result.append(cv2.resize(mask[y:y+h, x:x+w], (20, 32), interpolation=cv2.INTER_NEAREST))
    return result


class _ReadContext:
    """Share exact glyph scores across threshold attempts on one crop."""

    def __init__(self, image, bank):
        self.image = image
        self.bank = bank
        self.mask_data = None
        self.patterns = None
        self.rankings = {}

    def ranked_glyphs(self, fraction):
        if self.mask_data is None:
            self.mask_data = _mask_data(self.image)
        low, achromatic, bright = self.mask_data
        # Channel minima are integers. Equal floor thresholds form exactly
        # the same mask even when the requested fractions are different.
        threshold = int(min(255, max(40, bright * fraction)))
        if threshold not in self.rankings:
            mask = ((low > threshold) & achromatic).astype('uint8')
            self.rankings[threshold] = (_components(mask), [])
        glyphs, scores = self.rankings[threshold]
        for index, glyph in enumerate(glyphs):
            if index == len(scores):
                scores.append(self.rank(glyph))
            yield scores[index]

    def rank(self, glyph):
        if self.patterns is None:
            self.patterns = bank_matrix(self.bank)
        return rank_glyph(glyph, self.patterns)


# 2026-12-15 design 41 (user: "시탑돌리는데 반응도 늦고 인식도늦어 … 0.5초"): a glyph was compared with
# every stored variant one digit at a time and the bank was rebuilt for every read (tower floor
# 150 ms of a 174 ms battle frame). One matrix product gives the same integer intersections, so
# the IoU values, their order and every reading are unchanged (tests/test_numeric_matrix_20261215.py).
_BANKS = {}


def bank_matrix(bank):
    """Flattened variants of a digit bank, cached per bank object (banks are loaded once)."""
    key = id(bank)
    size = sum(len(v) for v in bank.values())
    cached = _BANKS.get(key)
    if cached is not None and cached[0] is bank and cached[1] == size:
        return cached[2]
    digits = []; rows = []; starts = []; offset = 0
    for digit, variants in bank.items():
        patterns = np.asarray(variants, dtype=bool)
        if not len(patterns):
            continue
        digits.append(digit); starts.append(offset); offset += len(patterns)
        rows.append(patterns.reshape(len(patterns), -1))
    flat = np.concatenate(rows) if rows else np.zeros((0, 0), bool)
    data = (digits, np.asarray(starts, dtype=np.intp), flat.astype(np.float32), flat.sum(axis=1).astype(np.int64))
    _BANKS.pop(key, None)
    while len(_BANKS) >= 64:  # banks built per call (ameria) must not accumulate
        _BANKS.pop(next(iter(_BANKS)))
    _BANKS[key] = (bank, size, data)
    return data


def rank_glyph(glyph, data):
    """[(best IoU, digit), ...] best first: identical to the per-digit logical_and loop."""
    digits, starts, flat, pattern_pixels = data
    if not digits:
        return []
    g = np.asarray(glyph, dtype=bool).reshape(-1)
    glyph_pixels = int(np.count_nonzero(g))
    intersections = (flat @ g.astype(np.float32)).astype(np.int64)  # exact: counts <= 640
    unions = pattern_pixels + glyph_pixels - intersections
    ratios = intersections / np.maximum(1, unions)
    best = np.maximum.reduceat(ratios, starts)
    scores = [(float(b), d) for b, d in zip(best, digits)]
    scores.sort(reverse=True)
    return scores


def _read_text(image, bank, fraction, digit_minimum=.78, margin=.05, *, context=None):
    if context is None:
        context = _ReadContext(image, bank)
    result = []
    for scores in context.ranked_glyphs(fraction):
        # The thin ratio separator loses more pixels on resampling than digits.
        minimum = .65 if scores[0][1] == '/' else digit_minimum
        if scores[0][0] < minimum or scores[0][0] - scores[1][0] < margin:
            return None
        result.append(scores[0][1])
    return ''.join(result) if 1 <= len(result) <= 13 else None


def _number(text):
    if text and re.fullmatch(r'(?:\d{1,7}|\d{1,3}(?:,\d{3}){1,2})', text):
        digits=text.replace(',','')
        return int(digits) if len(digits)<=7 else None
    return None


def read_number(image, bank, fraction=.9):
    context = _ReadContext(image, bank)
    number = _number(_read_text(image, bank, fraction, context=context))
    if number is not None:
        return number
    # Resampling changes antialiased edges. Keep the same glyph confidence
    # and require two independent masks to agree before recovering a reading.
    fractions = sorted(set((.50,.55,.60,.65,.75,.80,.85,.90,.95)))
    readings = [_number(_read_text(image, bank, f, context=context)) for f in fractions]
    accepted = [v for v in readings if v is not None]
    if len(accepted) >= 2 and len(set(accepted)) == 1:
        return accepted[0]
    if len(set(accepted)) > 1:
        return None
    # Small native glyphs lose edge pixels when enlarged. A lower overlap is
    # accepted only with a stronger runner-up separation and three matching
    # masks; conflicting values remain unknown. This applies to every digit.
    recovered = [_number(_read_text(image, bank, f, digit_minimum=.72, margin=.08, context=context))
                 for f in fractions]
    recovered = [v for v in recovered if v is not None]
    combined = accepted + recovered
    return combined[0] if len(recovered) >= 3 and len(set(combined)) == 1 else None



def _energy(text):
    parts=(text or '').split('/')
    if len(parts)!=2:return None
    current,maximum=(_number(part) for part in parts)
    if current is None or maximum is None or current>=100000 or maximum>=100000:
        return None
    return current


def read_energy(image, bank, fraction=.75):
    context = _ReadContext(image, bank)
    number=_energy(_read_text(image,bank,fraction,context=context))
    if number is not None:return number
    readings=[_energy(_read_text(image,bank,f,context=context)) for f in (.50,.55,.60,.65,.75,.80,.85,.90,.95)]
    accepted=[v for v in readings if v is not None]
    return accepted[0] if len(accepted)>=2 and len(set(accepted))==1 else None
