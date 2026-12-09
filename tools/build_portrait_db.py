"""Build data-reference/portrait-db.json (design 25 §16, K2; 2026-11-25).

Entries: every awakened monster's official icon (data-reference/monster-icons-swarfarm/, downloaded
with the user's OK) keyed by its 5-digit com2us id; in-game skin portraits collected from the
collection '형상 변환' screen (data-reference/portrait-skins/<cid>@skin<n>.png); confirmed real draft
portraits (data-reference/portrait-seen/<cid>@seen<n>.png). Also evaluates the official icons on our
own pool portraits (game crops with known ids) and prints top-1 accuracy and score gaps.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def build():
    cat = json.loads((ROOT / 'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))['monsters']
    rows = cat.values() if isinstance(cat, dict) else cat
    icons = ROOT / 'data-reference/monster-icons-swarfarm'
    entries = {}
    for m in rows:
        cid = str(m['com2us_id'])
        f = icons / (m.get('image_filename') or '')
        if len(cid) == 5 and (m.get('awaken_level') or 0) >= 1 and f.is_file():
            entries[cid] = {'cid': cid, 'source': 'swarfarm', 'path': str(f.relative_to(ROOT)).replace('\\', '/')}
    for folder, source in (('portrait-skins', 'skin'), ('portrait-seen', 'seen')):
        for f in sorted((ROOT / 'data-reference' / folder).glob('*@*.png')):
            cid = f.stem.split('@')[0]
            entries[f.stem] = {'cid': cid, 'source': source, 'path': str(f.relative_to(ROOT)).replace('\\', '/')}
    dst = ROOT / 'data-reference/portrait-db.json'
    dst.write_text(json.dumps({'schema': 1, 'entries': entries}, ensure_ascii=False, indent=0), encoding='utf-8')
    from rta_local.portraits import build_cache
    build_cache()                      # one npz for a fast load at runtime
    return dst, entries


def evaluate():
    from PIL import Image
    from rta_local import portraits
    portraits.database.cache_clear()
    prof = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
    ok = 0
    rows = []
    for cid, path in prof['portraits'].items():
        ranked = portraits.scores(Image.open(ROOT / path))
        top = ranked[0]
        right = next((r for r in ranked if r[1] == str(cid)), None)
        gap = top[0] - (ranked[1][0] if len(ranked) > 1 else 0)
        ok += top[1] == str(cid)
        rows.append((str(cid), top[1], round(top[0], 3), round(gap, 3), round(right[0], 3) if right else None))
    return ok, rows


if __name__ == '__main__':
    dst, entries = build()
    print(dst, len(entries))
    ok, rows = evaluate()
    print('pool portraits top-1', ok, '/', len(rows))
    for r in rows:
        print('  ', r)
