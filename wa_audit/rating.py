"""World Arena 승점/순위 per match (design 33 M3, 2026-12-01).

The first evidence frame of every match is the World Arena lobby (queue action); its top-right shows our 승점 (next to
the swords) and 순위 (next to the trophy) BEFORE that match. Read with Windows OCR (swmanager.honor) and stored in
data-runtime/wa-rating.sqlite3 — a separate file so the manager's world-arena.sqlite3 is never locked by this.
Read-only toward the game. All accounts (measurement, not outcome learning).

  python -X utf8 -m wa_audit.rating            # read matches not yet stored (all evidence), then report
  python -X utf8 -m wa_audit.rating --report   # report only
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
EVIDENCE = ROOT / 'data-runtime' / 'world-arena-evidence'
DB = ROOT / 'data-runtime' / 'wa-rating.sqlite3'
# 1920x1080 lobby. Points box = arena_tier.POINTS_BOX (a wider box reads the sword icon as a digit);
# rank box starts left of arena_tier.RANK_BOX so a 5-digit rank keeps its first digit.
POINTS_BOX = (1490, 85, 1625, 130)
RANK_BOX = (1665, 85, 1790, 132)
PER_CALL = 10            # matches per OCR call (2 crops each; honor.BATCH = 20)


def db():
    c = sqlite3.connect(DB, timeout=10)
    c.execute('create table if not exists rating (match_id text primary key, account text, at real, points integer,'
              ' rank integer, frame text, read_at real)')
    return c


def lobby_frame(folder):
    """(account, at, jpg) of the first lobby frame of a match folder, or None."""
    for meta in sorted(folder.glob('[0-9][0-9][0-9][0-9].json'))[:6]:
        try:
            j = json.loads(meta.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if j.get('stage') == 'lobby' and meta.with_suffix('.jpg').exists():
            return j.get('account'), j.get('at'), meta.with_suffix('.jpg')
    return None


def _crops(jpg):
    from PIL import Image, ImageOps
    im = Image.open(jpg)
    w, h = im.size
    sc = lambda b: tuple(round(v * (w / 1920 if i % 2 == 0 else h / 1080)) for i, v in enumerate(b))
    return [ImageOps.grayscale(im.crop(sc(b))).resize((420, 140)) for b in (POINTS_BOX, RANK_BOX)]


def _valid(points, rank):
    points = points if type(points) is int and 500 <= points <= 4000 else None
    rank = rank if type(rank) is int and 1 <= rank <= 10_000_000 else None
    # A batched rank OCR sometimes returns '1' (row shift / trophy). Top-100 needs 1400+ points (arena_tier table).
    if rank is not None and rank <= 100 and (points is None or points < 1400):
        rank = None
    return points, rank


# 승점 digits: Windows OCR drops this bold rounded font in ~22% of frames (691/882 read, 12-01) and reads the sword
# icon as a leading '1' (829 -> 1829). Digit templates built from 680 OCR-labelled frames (holdout 340/340 agree).
TEMPLATES = Path(__file__).with_name('points_digits.npz')
_T = {}
DIGIT_MAX_DIST = 60.0     # labelled digits: p99 18, max 30; a sword-icon fragment ~135


def _digit_parts(jpg):
    import numpy as np
    from PIL import Image
    im = jpg if hasattr(jpg, 'convert') else Image.open(jpg)   # 2026-12-06: live frames (PIL) as well as files
    a = np.asarray(im.convert('RGB').resize((1920, 1080)), dtype=np.int16)[85:130, 1440:1630]
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    m = (r > 190) & (g > 190) & (b > 180) & ((r - b) < 45)          # white digits, not the gold icon
    cols = m.sum(0) > 0
    comps, x = [], 0
    while x < len(cols):
        if cols[x]:
            s = x
            while x < len(cols) and cols[x]:
                x += 1
            comps.append((s, x))
        else:
            x += 1
    comps = [c for c in comps if c[1] - c[0] >= 4 and m[:, c[0]:c[1]].sum() > 40]
    if not comps:
        return []
    right = comps[-1][1]                                         # right-aligned, at most 4 digits (~100 px)
    out = []
    for s, e in (c for c in comps if c[0] >= right - 104):
        sub = m[:, s:e]
        ys = np.where(sub.any(1))[0]
        im = Image.fromarray((sub[ys.min():ys.max() + 1] * 255).astype(np.uint8)).resize((16, 24))
        out.append(np.concatenate([np.asarray(im, dtype=np.float32).ravel() / 255, [(e - s) / 25.0]]))
    return out


def points_by_template(jpg):
    import numpy as np
    if not _T:
        if not TEMPLATES.exists():
            return None
        _T.update(dict(np.load(TEMPLATES)))
    s = ''
    for i, v in enumerate(_digit_parts(jpg)):
        d, ch = min((float(np.sum((t - v) ** 2)), k) for k, t in _T.items())
        if d > DIGIT_MAX_DIST:
            if s:                      # an unknown shape after digits started: unreadable
                return None
            continue                   # leading icon fragment
        s += ch
    return int(s) if s and len(s) <= 4 else None


def read(items):
    """items: [(match_id, account, at, jpg)] -> rows (match_id, account, at, points, rank, frame).
    Points by digit templates (OCR fallback), rank by Windows OCR."""
    from swmanager.honor import HonorLedger
    rows = []
    for i in range(0, len(items), 2 * PER_CALL):
        chunk = items[i:i + 2 * PER_CALL]
        ranks = HonorLedger.ocr([_crops(it[3])[1] for it in chunk])
        for k, (mid, acc, at, jpg) in enumerate(chunk):
            p, r = points_by_template(jpg), ranks[k]
            if _valid(p, r)[1] is None:
                r = None
            if p is None or r is None:
                p2, r2 = HonorLedger.ocr(_crops(jpg))
                p = p if p is not None else (p2 if type(p2) is int and p2 < 1800 else None)   # '1'+icon misread
                r = r if r is not None else r2
            p, r = _valid(p, r)
            rows.append((mid, acc, at, p, r, str(jpg.relative_to(ROOT))))
    return rows


def pending(limit=None):
    with db() as c:
        done = {m for (m,) in c.execute('select match_id from rating')}
    out = []
    for folder in sorted(EVIDENCE.iterdir(), key=lambda p: p.stat().st_mtime):
        if not folder.is_dir() or folder.name in done:
            continue
        lf = lobby_frame(folder)
        if lf:
            out.append((folder.name, lf[0], lf[1], lf[2]))
    return out[:limit] if limit else out


def update(limit=None):
    items = pending(limit)
    rows = read(items) if items else []
    with db() as c:
        c.executemany('insert or replace into rating values (?,?,?,?,?,?,?)', [r + (time.time(),) for r in rows])
    return rows


def series(account):
    with db() as c:
        return c.execute('select match_id, at, points, rank from rating where account=? and points is not null '
                         'order by at', (account,)).fetchall()


def report():
    lines = []
    for acc in ('account1', 'account2', 'account3'):
        s = series(acc)
        if not s:
            continue
        # a single misread (e.g. 1929 for 1029) shows as a jump that comes straight back: drop it
        clean = [x for i, x in enumerate(s)
                 if not (0 < i < len(s) - 1 and abs(x[2] - s[i - 1][2]) > 60 and abs(x[2] - s[i + 1][2]) > 60)]
        by_day = {}
        for mid, at, p, r in clean:
            by_day.setdefault(time.strftime('%Y-%m-%d', time.localtime(at)), []).append((p, r))
        lines.append('%s: %d판 승점 판독 (이상치 %d 제외)' % (acc, len(s), len(s) - len(clean)))
        for d, v in sorted(by_day.items()):
            lines.append('  %s  시작 %d → 마지막 %d (%+d)  순위 %s → %s  n=%d' % (
                d, v[0][0], v[-1][0], v[-1][0] - v[0][0], v[0][1], v[-1][1], len(v)))
    return '\n'.join(lines)


if __name__ == '__main__':
    if '--report' not in sys.argv:
        rows = update()
        print('read %d matches, %d with points' % (len(rows), sum(1 for r in rows if r[3] is not None)))
    print(report())
