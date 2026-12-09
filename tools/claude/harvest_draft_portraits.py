"""Label unnamed opponent draft portraits from the same match's battle identification (design 34 R1, 2026-12-02).

Ban-stage records (draft-reasons 'ban') name 5/5 opponents in only 71-75% of matches. For a record with exactly ONE
unnamed slot, the enemy the battle named (>= 3 rows) that is not among the four ban-named ids is that slot's monster.
The slot is cropped from the ban-stage evidence frame (layout chosen by which box set re-identifies the named slots)
and saved as data-reference/portrait-seen/<cid>@seen<match8>.png (rta_local.portrait.DenseCatalogPortraits uses them).
  --until YYYY-MM-DD   harvest only matches up to this day (keep later days for evaluation)
  --dry                count only
"""
import collections
import glob
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from swmanager.world_arena_adapter import OPP, OPP_ALTERNATE  # noqa: E402

RT = ROOT / 'data-runtime'
OUT = ROOT / 'data-reference' / 'portrait-seen'


def battle_ids():
    out = {}
    for f in glob.glob(str(RT / 'wa-matchlog' / '*.jsonl')):
        cnt = collections.Counter()
        with open(f, encoding='utf-8') as fh:
            for line in fh:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                for e in j.get('enemies') or ():
                    if e.get('cid'):
                        cnt[str(e['cid'])] += 1
        out[Path(f).stem] = cnt
    return out


def ban_frame(match):
    folder = RT / 'world-arena-evidence' / match
    best = None
    for meta in sorted(folder.glob('[0-9][0-9][0-9][0-9].json')):
        try:
            if json.loads(meta.read_text(encoding='utf-8')).get('stage') == 'ban' and meta.with_suffix('.jpg').exists():
                best = meta.with_suffix('.jpg')      # the last ban frame: every slot filled and settled
        except (OSError, ValueError):
            continue
    return best


def crops(jpg, boxes):
    im = np.asarray(Image.open(jpg).convert('RGB').resize((1000, 562)))
    return [im[y1:y2, x1:x2] for x1, y1, x2, y2 in boxes]


def main():
    until = sys.argv[sys.argv.index('--until') + 1].replace('-', '') if '--until' in sys.argv else None
    dry = '--dry' in sys.argv
    from rta_local.portrait import DenseCatalogPortraits
    dense = DenseCatalogPortraits(ROOT / 'data-reference' / 'swarfarm')
    bids = battle_ids()
    stat = collections.Counter()
    saved = []
    for f in sorted(glob.glob(str(RT / 'draft-reasons' / '*.jsonl'))):
        if until and Path(f).stem[:8] > until:
            continue
        for line in open(f, encoding='utf-8'):
            j = json.loads(line)
            if j['kind'] != 'ban':
                continue
            slots = {s['slot']: s['id'] for s in j.get('slots') or () if s.get('id')}
            if len(slots) != 4:
                continue
            stat['one_unnamed'] += 1
            missing = [i for i in range(5) if 'opponent:%d' % i not in slots]
            battle = bids.get(j['match_id']) or {}
            extra = [c for c, n in battle.items() if c not in slots.values() and n >= 3]
            if len(missing) != 1 or len(extra) != 1:
                stat['ambiguous'] += 1
                continue
            jpg = ban_frame(j['match_id'])
            if jpg is None:
                stat['no_frame'] += 1
                continue
            # layout: the box set that re-identifies more of the four named slots
            best_boxes, best_hits = None, -1
            for boxes in (OPP, OPP_ALTERNATE):
                cs = crops(jpg, boxes)
                hits = sum(dense.identify(np.ascontiguousarray(cs[int(s.split(":")[1])])) == cid for s, cid in slots.items())
                if hits > best_hits:
                    best_boxes, best_hits = boxes, hits
            if best_hits < 2:
                stat['layout_unsure'] += 1
                continue
            crop = crops(jpg, best_boxes)[missing[0]]
            if crop.std() < 25:                       # empty / dark slot
                stat['blank'] += 1
                continue
            stat['labelled'] += 1
            name = '%s@seen%s.png' % (extra[0], j['match_id'][:8])
            saved.append(name)
            if not dry:
                OUT.mkdir(parents=True, exist_ok=True)
                Image.fromarray(crop).save(OUT / name)
    if not dry:
        stat['conflict_removed'] = drop_conflicts()
    print(dict(stat))
    print('labels', collections.Counter(n.split('@')[0] for n in saved).most_common(20))


def face(path):
    im = np.asarray(Image.open(path).convert('RGB').resize((100, 100))).astype(np.float32)
    return cv2.GaussianBlur(im, (3, 3), 0)[35:73, 40:88]


def drop_conflicts(same=.90):
    """Two near-identical crops with different labels: a battle misidentification -> remove both."""
    files = sorted(OUT.glob('*@seen*.png'))
    faces = {f: face(f) for f in files}
    bad = set()
    for i, a in enumerate(files):
        for b in files[i + 1:]:
            if a.stem.split('@')[0] == b.stem.split('@')[0]:
                continue
            v = cv2.matchTemplate(faces[a], faces[b], cv2.TM_CCOEFF_NORMED)[0][0]
            if v >= same:
                bad.update((a, b))
    for f in bad:
        f.unlink()
    return len(bad)


if __name__ == '__main__':
    main()
