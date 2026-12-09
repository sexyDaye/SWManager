"""Arena tier (일반 아레나 등급) from the lobby's points and ranking, with a theme.

User 2026-11-13: show each account's current tier (as of its last Arena visit)
as a theme in the manager and the KakaoTalk report image, changing by itself
when the tier changes. Table read from the in-game '보상' tab (account1,
qa-native/arena-tier-20261113): a tier needs BOTH points >= min and rank <= max.
"""
import time

# (name, stars, min points, max rank or None)
TIERS = [
    ('레전드', 0, 1500, 1),
    ('수호자', 3, 1400, 25), ('수호자', 2, 1400, 50), ('수호자', 1, 1400, 100),
    ('심판자', 3, 1300, 200), ('심판자', 2, 1300, 300), ('심판자', 1, 1300, 500),
    ('정복자', 3, 1200, 1000), ('정복자', 2, 1200, 1500), ('정복자', 1, 1200, 2500),
    ('승부사', 3, 1100, 3500), ('승부사', 2, 1100, 4500), ('승부사', 1, 1100, 6000),
    ('도전자', 3, 1050, 7500), ('도전자', 2, 1000, 9000), ('도전자', 1, 0, None),
]

# theme: (main colour, dark tint for fills, light text)
THEMES = {
    '레전드': ('#d77cff', '#3d2150', '#f3d9ff'),
    '수호자': ('#ff6b6b', '#4a1f26', '#ffd6d6'),
    '심판자': ('#3fd6c8', '#163f3c', '#cdfaf5'),
    '정복자': ('#f5c242', '#45391a', '#fff0c4'),
    '승부사': ('#c9d3e0', '#2f3743', '#f1f5fa'),
    '도전자': ('#d99863', '#43301f', '#f8e2cf'),
}
NONE_THEME = ('#2b3a50', '#1f2e44', '#a4b5cc')

# Lobby top-right numbers at 1920x1080 (points next to the swords, rank next to the trophy).
POINTS_BOX = (1490, 85, 1625, 130)
RANK_BOX = (1690, 85, 1790, 130)


def tier_for(points, rank):
    if type(points) is not int:
        return None
    for name, stars, minimum, max_rank in TIERS:
        if points >= minimum and (max_rank is None or (type(rank) is int and rank <= max_rank)):
            return name, stars
    return '도전자', 1


def label(info):
    if not info or not info.get('tier'):
        return ''
    return info['tier'] + ('★' * info.get('stars', 0))


def theme(info):
    return THEMES.get((info or {}).get('tier'), NONE_THEME)


def read_lobby(image):
    """(points, rank) from an Arena lobby frame, or (None, None)."""
    from PIL import ImageOps
    from .honor import HonorLedger
    w, h = image.size
    scale = lambda box: tuple(round(v * (w / 1920 if i % 2 == 0 else h / 1080)) for i, v in enumerate(box))
    crops = [ImageOps.grayscale(image.crop(scale(box))).resize((420, 140)) for box in (POINTS_BOX, RANK_BOX)]
    points, rank = HonorLedger.ocr(crops)
    # Windows OCR sometimes omits a shorter number when the two rows share
    # an atlas (1313 was read while 237 vanished). Retry only the missing row.
    if points is None:points=HonorLedger.ocr([crops[0]])[0]
    if rank is None:rank=HonorLedger.ocr([crops[1]])[0]
    if type(points) is int and not 0 <= points <= 5000:
        points = None
    if type(rank) is int and not 1 <= rank <= 10_000_000:
        rank = None
    return points, rank


def record(store, account, points, rank, *, observed_at=None):
    """Save one complete observation; never combine a new score with an old rank."""
    old = store.flag(account, 'arena_tier') or {}
    if type(points) is not int or not 0<=points<=5000 or type(rank) is not int or not 1<=rank<=10_000_000:
        return old
    observed_at=time.time() if observed_at is None else observed_at
    if observed_at<old.get('at',0):return old
    found = tier_for(points, rank)
    if not found:
        return old
    info = {'points': points, 'rank': rank, 'tier': found[0], 'stars': found[1], 'at': observed_at}
    store.flag(account, 'arena_tier', info)
    return info


def style(info):
    """Same colour per tier; more ornate with each star (user 2026-11-13).

    level 1 = ★, 2 = ★★, 3 = ★★★, 4 = 레전드. Returns drawing parameters used
    by the report image and the manager cards.
    """
    info = info or {}
    if not info.get('tier'):
        return None
    main, tint, light = theme(info)
    level = 4 if info['tier'] == '레전드' else max(1, min(3, info.get('stars', 1)))
    return {
        'level': level, 'main': main, 'tint': tint, 'light': light,
        'border': {1: 2, 2: 3, 3: 4, 4: 5}[level],            # card outline width
        'band': {1: 4, 2: 8, 3: 12, 4: 16}[level],            # top colour band height
        'gradient': level >= 3,                               # band fades main -> light
        'inner': level >= 2,                                  # second inner outline
        'glow': level >= 3,                                   # soft glow around the card
        'badge_solid': level >= 2,                            # badge filled with the main colour
        'sparkles': {1: 0, 2: 0, 3: 3, 4: 6}[level],          # small star marks on the band
    }
