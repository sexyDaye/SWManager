"""Review the last N enemy captures (tools/claude/enemy_capture.py) for recognition errors (2026-11-29 user: 60판마다 확인).

Automatic flags per match:
  unnamed      fewer than 4 named enemies in battle
  duplicate    the same monster id twice
  not_drafted  a battle id that is not among the draft (ban-stage) ids of that match
  element      a battle id whose family (id without last digit) was drafted in another element (프라하/기아나 type)
Prints a summary and writes review sheets qa-native/enemy-capture/review-<stamp>-NN.jpg (12 named frames each) to look at.
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/check_enemy_ids.py [last=60]
"""
import json
import sys
import time
from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
N = int(sys.argv[1]) if len(sys.argv) > 1 else 60
rows = [json.loads(l) for l in (ROOT / 'data-runtime/enemy-capture.jsonl').read_text(encoding='utf8').splitlines() if l.strip()]
last = {}
for r in rows:
    last[(r['account'], r['match'])] = r          # the most complete capture of each match
recs = list(last.values())[-N:]
flags = Counter(); lines = []
for r in recs:
    ids = [str(e['cid']) for e in r['enemies'] if e.get('cid')]
    draft = {str(v) for v in (r.get('draft') or {}).values() if v}
    f = []
    if len(ids) < 4:
        f.append('unnamed %d' % (4 - len(ids)))
    if len(set(ids)) < len(ids):
        f.append('duplicate')
    for c in ids:
        if draft and c not in draft:
            fam = [d for d in draft if d[:-1] == c[:-1]]
            f.append(('element %s(draft %s)' % (c, fam[0])) if fam else 'not_drafted %s' % c)
    for x in f:
        flags[x.split()[0]] += 1
    if f:
        lines.append('%s %s %s: %s | battle %s draft %s' % (r['at'][5:16], r['account'], r['match'][:8], '; '.join(f),
                                                         ','.join(e.get('name') or '?' for e in r['enemies']), sorted(draft)))
print('captures %d (last %d matches): ok %d, flagged %d %s' % (len(rows), len(recs), len(recs) - len(lines), len(lines), dict(flags)))
for l in lines:
    print(' ', l)
stamp = time.strftime('%Y%m%d-%H%M')
font = ImageFont.truetype('C:/Windows/Fonts/malgunbd.ttf', 18)
for k in range(0, len(recs), 12):
    sheet = Image.new('RGB', (4 * 480, 3 * 290), (20, 20, 20)); dr = ImageDraw.Draw(sheet)
    for i, r in enumerate(recs[k:k + 12]):
        p = ROOT / 'qa-native/enemy-capture' / r['file'].replace('.jpg', '-named.jpg')
        if not p.exists():
            continue
        im = Image.open(p).convert('RGB').crop((0, 0, 1920, 620)).resize((480, 155))
        x, y = (i % 4) * 480, (i // 4) * 290
        sheet.paste(im, (x, y))
        dr.text((x + 4, y + 158), '%s %s %s' % (r['at'][5:16], r['account'], r['match'][:8]), font=font, fill=(200, 200, 200))
        dr.text((x + 4, y + 182), ', '.join(e.get('name') or '?' for e in r['enemies']), font=font, fill=(255, 230, 0))
        dr.text((x + 4, y + 206), 'draft ' + ','.join(sorted(str(v) for v in (r.get('draft') or {}).values())), font=font, fill=(150, 200, 255))
    out = ROOT / 'qa-native/enemy-capture' / ('review-%s-%02d.jpg' % (stamp, k // 12))
    sheet.save(out, quality=80)
    print('sheet', out.relative_to(ROOT))
