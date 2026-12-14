"""Enroll newly favorited monsters' in-game portraits for the draft (design 43 §7, 2026-12-14).

The draft reads our own pool tiles only against per-account crops (profile 'portraits' ->
profiles/templates/world_arena/rosters/<account>/<cid>.png, 73x73 tiles). Monsters added to the in-game favorites for
the Special League (natural 2-4 star) have no crop yet, so they would never be picked. This tool cuts them from a
screenshot of a World Arena pick screen (adb screencap, a saved draft evidence frame, or a user photo).

  enroll_roster_portraits.py <account> <image> [<image> ...]            list the pool tiles and what they look like
  enroll_roster_portraits.py <account> <image> ... --ids 14034,12131 --apply
                                                                          save crops of these new favorites + add them
                                                                          to the profile (--apply always needs --ids: the
                                                                          ids the user added in game, never a guess)
  enroll_roster_portraits.py <account> <image> --box x1,y1,x2,y2 --id <cid> [--apply]
                                                                          a hand-picked crop from any screenshot
<account>: account1, account2, account3, account3-hunik (profiles/world-arena-<account>.json).
Coordinates are in the 1000x562 frame. Offline only: no emulator, no input. A running manager picks the change up
after its next restart (WorldScreenAdapter requires profile favorites == controller favorites).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SIZE = (1000, 562)
TILE = 73
MIN_SCORE = .80
MIN_MARGIN = .03


def grids():
    """Every pool layout the adapter uses (swmanager/world_arena_adapter.pool_grid)."""
    fixed = [(154 + 84 * c, 387 + 82 * r) for r in range(2) for c in range(10)]
    yield 'fixed', fixed
    for start in (70, 82):
        first = start if start >= 70 else start + 84
        yield 'origin%d' % start, [(first + 84 * c, 387 + 82 * r) for r in range(2) for c in range(11)
                                   if first + 84 * c + 73 <= 1000]


def frame(path):
    return Image.open(path).convert('RGB').resize(SIZE, Image.Resampling.LANCZOS)


def read_tile(crop):
    """(cid or None, top 3). Elemental variants share the drawing: near-ties go to rta_local.portraits.resolve
    (colour decides, as for opponent portraits); anything still ambiguous is left out, never guessed."""
    from rta_local.portraits import resolve, scores
    ranked = scores(np.asarray(crop))
    if not ranked or ranked[0][0] < MIN_SCORE:
        return None, ranked[:3]
    best, rule = resolve(ranked, MIN_MARGIN)
    return (str(best[1]) if best and rule in ('clear', 'hue') else None), ranked[:3]


def wanted(images, ids):
    """{cid: (crop, score, source)} for the given ids: the tile (any image, any layout) where the id scores best,
    if that is >= MIN_SCORE and the id is within MIN_MARGIN of the tile's best reading (elemental twins: the colour
    rule must not prefer another element)."""
    from rta_local.portraits import resolve, scores
    found = {}
    for path in images:
        im = frame(path)
        for _, cells in grids():
            for x, y in cells:
                crop = im.crop((x, y, x + TILE, y + TILE))
                ranked = scores(np.asarray(crop))
                if not ranked:
                    continue
                best, rule = resolve(ranked, MIN_MARGIN)
                for score, cid, _, _ in ranked[:3]:
                    cid = str(cid)
                    if cid not in ids or score < MIN_SCORE or ranked[0][0] - score > MIN_MARGIN:
                        continue
                    if best and rule in ('clear', 'hue') and str(best[1]) != cid:
                        continue
                    if cid not in found or score > found[cid][1]:
                        found[cid] = (crop, score, '%s@%d,%d' % (path, x, y))
    return found


def scan(images):
    """{cid: (crop, score, source)} for confident tiles, best layout per image."""
    found = {}
    for path in images:
        im = frame(path)
        best = None
        for name, cells in grids():
            reads = []
            for x, y in cells:
                crop = im.crop((x, y, x + TILE, y + TILE))
                cid, top = read_tile(crop)
                reads.append((cid, top, crop, (x, y)))
            known = sum(r[0] is not None for r in reads)
            if best is None or known > best[0]:
                best = (known, name, reads)
        known, name, reads = best
        print('%s: layout %s, %d/%d tiles named' % (path, name, known, len(reads)))
        for cid, top, crop, xy in reads:
            label = ', '.join('%s %.3f' % (c, s) for s, c, _, _ in top)
            print('  %s -> %s   [%s]' % (xy, cid or '?', label))
            if cid and (cid not in found or top[0][0] > found[cid][1]):
                found[cid] = (crop, top[0][0], str(path))
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('account')
    ap.add_argument('images', nargs='+')
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--box')
    ap.add_argument('--id')
    ap.add_argument('--ids', help='comma separated com2us ids to enroll')
    ap.add_argument('--profiles', default=str(ROOT / 'profiles'))
    ap.add_argument('--rosters', default=str(ROOT / 'profiles/templates/world_arena/rosters'))
    a = ap.parse_args(argv)
    profile_path = Path(a.profiles) / ('world-arena-%s.json' % a.account)
    original = profile_path.read_bytes().decode('utf-8')
    profile = json.loads(original)
    catalog = json.loads((ROOT / 'data-reference/swarfarm/catalog.json').read_text(encoding='utf-8'))['monsters']
    if a.box:
        if not a.id:
            raise SystemExit('--box needs --id <com2us id>')
        x1, y1, x2, y2 = (int(v) for v in a.box.split(','))
        crop = frame(a.images[0]).crop((x1, y1, x2, y2)).resize((TILE, TILE), Image.Resampling.LANCZOS)
        cid, top = read_tile(crop)
        print('box read as %s %s' % (cid, [(c, s) for s, c, _, _ in top]))
        found = {str(a.id): (crop, top[0][0] if top else 0, a.images[0])}
    elif a.ids:
        ids = {i.strip() for i in a.ids.split(',') if i.strip()}
        found = wanted(a.images, ids)
        for cid in sorted(ids - set(found)):
            print('  %s: no tile clearly shows it (not on these pages, or an elemental twin is closer)' % cid)
    else:
        found = scan(a.images)
        if a.apply:
            raise SystemExit('--apply needs --ids (or --box/--id): name the monsters added in game')
    have = {str(k) for k in profile.get('portraits', {})}
    new = {cid: v for cid, v in found.items() if cid not in have}
    try:
        from rta_local.special_league import stars
    except Exception:
        stars = None
    print('\n%s: %d named, %d already enrolled, %d new' % (a.account, len(found), len(found) - len(new), len(new)))
    for cid, (crop, score, src) in sorted(new.items()):
        m = catalog.get(cid, {})
        print('  NEW %s %s (%s)%s score %.3f' % (cid, m.get('name', '?'), m.get('element', '?'),
              (' %d stars' % stars(cid)) if stars else '', score))
        if cid not in catalog:
            print('    not in the SWARFARM catalog: skipped')
    new = {cid: v for cid, v in new.items() if cid in catalog}
    if not a.apply:
        print('\n(dry run; add --apply to save the crops and update %s)' % profile_path.name)
        return new
    folder = Path(a.rosters) / a.account
    folder.mkdir(parents=True, exist_ok=True)
    for cid, (crop, _, _) in new.items():
        target = folder / ('%s.png' % cid)
        crop.save(target)
        try:
            stored = target.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            stored = target.resolve().as_posix()
        profile.setdefault('portraits', {})[cid] = stored
        if cid not in [str(i) for i in profile.get('favorites', [])]:
            profile.setdefault('favorites', []).append(cid)
    text = json.dumps(profile, ensure_ascii=False, indent=2) + ('\n' if original.endswith('\n') else '')
    if '\r\n' in original:
        text = text.replace('\n', '\r\n')      # keep the file's CRLF
    profile_path.write_bytes(text.encode('utf-8'))
    print('saved %d crops, %s updated; restart the manager to use them' % (len(new), profile_path.name))
    return new


if __name__ == '__main__':
    main()
