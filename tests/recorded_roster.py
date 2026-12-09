"""Account 2 roster as it was when the 2026-11-03..11-05 replay evidence was recorded.

2026-11-24 (docs/design/23-okjeol-ok3.md 5-1): the account2 pick pool became the 38 in-game
World Arena favorites — Laika/Daphnis/Tesarion removed, 7 storage monsters added. Replays of
older frames must use the roster they were recorded with.
2026-12-04 16:4x (docs/okjeol/pick-plan-20261204.md 즐겨찾기 교체): favorites 37 -> 39, five removed and seven added
(at the end of the list). `before_20261204` restores the 37; recorded_account2 applies it first.
"""
import copy

REMOVED_20261124 = {  # id: (index in the old favorites list, portrait used then)
    '16612': (4, 'evidence/user-rosters-20261103/portraits/account2-0-5.png'),
    '21112': (7, 'evidence/user-rosters-20261103/portraits/account2-1-2.png'),
    '19212': (28, 'evidence/user-rosters-20261103/portraits/account2-4-5.png'),
}
ADDED_20261124 = ('19712', '22611', '16111', '26313', '31311', '30012', '15713')
REMOVED_20261204 = {  # id: (index in the 37-favorites list, portrait used then)
    '26312': (4, 'evidence/user-rosters-20261103/portraits/account2-1-0.png'),
    '13811': (19, 'evidence/user-rosters-20261103/portraits/account2-3-4.png'),
    '28615': (26, 'evidence/user-rosters-20261103/portraits/account2-5-1.png'),
    '14512': (27, 'evidence/user-rosters-20261103/portraits/account2-5-3.png'),
    '30614': (28, 'evidence/user-rosters-20261103/portraits/account2-5-4.png'),
}
ADDED_20261204 = ('17012', '28311', '29111', '20513', '14712', '21113', '33112')


def before_20261204(profile):
    """Return a copy of the account2 profile with the 37 favorites and portraits of 2026-11-27..12-04 16:4x."""
    p = copy.deepcopy(profile)
    favorites = [m for m in p['favorites'] if m not in ADDED_20261204]
    for mid, (index, portrait) in sorted(REMOVED_20261204.items(), key=lambda kv: kv[1][0]):
        if mid not in favorites:
            favorites.insert(index, mid)
        p['portraits'][mid] = portrait
    for mid in ADDED_20261204:
        p['portraits'].pop(mid, None)
    p.pop('pick_hold', None)
    p['favorites'] = favorites
    return p


def recorded_account2(profile):
    """Return a copy of the account2 profile with the pre-2026-11-24 favorites and portraits."""
    p = before_20261204(profile)
    favorites = [m for m in p['favorites'] if m not in ADDED_20261124]
    for mid, (index, portrait) in sorted(REMOVED_20261124.items(), key=lambda kv: kv[1][0]):
        if mid not in favorites:
            favorites.insert(index, mid)
        p['portraits'][mid] = portrait
    for mid in ADDED_20261124:
        p['portraits'].pop(mid, None)
    p['favorites'] = favorites
    return p
