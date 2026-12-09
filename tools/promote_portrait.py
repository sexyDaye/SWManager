"""Turn a confirmed unknown opponent portrait into a learned template (design 25 §16, K4; 2026-11-25).

Draft portraits the recognizer could not name are saved by the adapter to
data-runtime/unknown-portraits/<date>-<match>-<slot>.png. Once the monster is known (battle
evidence, match log, or a person), promote it:
    promote_portrait.py <png> <com2us id>     -> data-reference/portrait-seen/<cid>@seen<n>.png
    promote_portrait.py --list                -> unknown portraits with the recognizer's top-3 guesses
and the portrait DB is rebuilt (a running manager picks it up after its next restart).
Skins the store cannot show (only one portrait per monster there) are covered this way.
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
UNKNOWN = ROOT / 'data-runtime/unknown-portraits'
SEEN = ROOT / 'data-reference/portrait-seen'


def promote(png, cid):
    src = Path(png)
    if not src.exists():
        raise SystemExit('no such file: %s' % src)
    SEEN.mkdir(parents=True, exist_ok=True)
    n = 1 + sum(1 for _ in SEEN.glob('%s@seen*.png' % cid))
    dst = SEEN / ('%s@seen%d.png' % (cid, n))
    shutil.copy(src, dst)
    from build_portrait_db import build
    build()
    return dst


def listing():
    from PIL import Image
    from rta_local.portraits import scores
    for f in sorted(UNKNOWN.glob('*.png')):
        top = scores(Image.open(f))[:3]
        print(f.name, [(c, s) for s, c, _, _ in top])


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--list':
        listing()
    elif len(sys.argv) == 3:
        print(promote(sys.argv[1], sys.argv[2]))
    else:
        print(__doc__)
