"""2026-11-29 22:20 user: "내 3계정의 모든 경기 … 상대방 이름 떴을 때 네 마리 모두 보이게 항상 캡처해서 저장 … 60판 쌓일 때마다
제대로 인식 못한 게 없는지 확인".

Runs beside the manager (read-only: no input). For every World Arena match of account1-3 it waits until the battle
shows all four enemy HP bars and the bot has named its enemies (data-runtime/wa-threat-live-<account>.json), then saves
  qa-native/enemy-capture/<account>/<YYYYmmdd-HHMMSS>-<match8>.jpg        full frame (no overlay)
  qa-native/enemy-capture/<account>/<YYYYmmdd-HHMMSS>-<match8>-named.jpg  the bot's names drawn at each enemy
  data-runtime/enemy-capture.jsonl  {account, match, at, file, enemies:[{point, cid, name}], draft:[cids from the ban stage]}
A second capture is taken if the first had fewer than four named enemies and a later frame has all four.
Spectated replays are captured by tools/claude/replay_watch.py (qa-native/replay-rec/<key>/, start + every 0.25 s).
Frames come from the MuMu renderer DLL (read only), ADB screencap as fallback.

Usage: .venv/Scripts/python.exe -X utf8 -u tools/claude/enemy_capture.py
Check: .venv/Scripts/python.exe -X utf8 tools/claude/check_enemy_ids.py [last=60]
"""
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
ADB = 'C:/Program Files/Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe'
ACCOUNTS = {'account1': (4, '127.0.0.1:16512'), 'account2': (5, '127.0.0.1:16544'), 'account3': (3, '127.0.0.1:16480')}
OUT = ROOT / 'qa-native/enemy-capture'
LOG = ROOT / 'data-runtime/enemy-capture.jsonl'
FONT = ImageFont.truetype('C:/Windows/Fonts/malgunbd.ttf', 34)
_renderers = {}


def grab(acc):
    idx, serial = ACCOUNTS[acc]
    try:
        r = _renderers.get(acc)
        if r is None:
            from rta_local.renderer import MuMuRenderer
            r = MuMuRenderer.for_device(ADB, Path('C:/Program Files/Netease/MuMuPlayer/vms/MuMuPlayerGlobal-15.0-%d/configs/vm_config.json' % idx).resolve())
            r._open(); _renderers[acc] = r
        return np.asarray(r._capture())
    except Exception:
        _renderers.pop(acc, None)
        out = subprocess.run([ADB, '-s', serial, 'exec-out', 'screencap', '-p'], capture_output=True).stdout
        return np.asarray(Image.open(io.BytesIO(out)).convert('RGB'))


def enemy_bars(im):
    """Top-row HP bars (same rule as the replay recorder: dark top frame, ATB track, white level disc)."""
    small = cv2.resize(im, (1000, 562), interpolation=cv2.INTER_AREA)
    r, g, b = (small[..., i].astype(float) for i in range(3))
    m = ((g > 80) & (g > r * 1.35) & (b < 120)).astype(np.uint8)
    m[:20] = 0; m[200:] = 0
    _, _, st, _ = cv2.connectedComponentsWithStats(m)
    out = []
    for x, y, w, h, area in st[1:]:
        if not (1 <= w <= 115 and 3 <= h <= 12 and area >= w * 2):
            continue
        disc = small[max(0, y - 12):y + 20, max(0, x - 38):max(0, x - 5)]
        white = (disc.min(2) > 170) & (disc.max(2).astype(int) - disc.min(2) < 80)
        top = small[max(0, y - 7):y, x:x + 85]; track = small[y + h:y + 22, x:x + 85]
        if top.shape[1] != 85 or not track.size or white.sum() < 140:
            continue
        if (top.max(2) < 120).sum(1).max() < 80 or ((track.max(2) < 110).sum(1) >= 60).sum() < 2:
            continue
        if not any(abs(o - x) <= 25 for o in out):
            out.append(int(x))
    return out


def draft_ids(acc, match):
    """Opponent ids the draft stage recorded for this match (ban record), for comparison."""
    for f in sorted((ROOT / 'data-runtime/draft-reasons').glob('*.jsonl'))[-2:]:
        for l in reversed(f.read_text(encoding='utf8').splitlines()):
            if match[:12] in l and '"kind": "ban"' in l:
                try:
                    d = json.loads(l)
                except ValueError:
                    continue
                return {s['slot']: s['id'] for s in d.get('slots') or ()}
    return {}


def save(acc, match, im, enemies):
    stamp = time.strftime('%Y%m%d-%H%M%S')
    folder = OUT / acc; folder.mkdir(parents=True, exist_ok=True)
    base = '%s-%s' % (stamp, match[:8])
    Image.fromarray(im).save(folder / (base + '.jpg'), quality=90)
    named = Image.fromarray(im).copy(); dr = ImageDraw.Draw(named)
    sx, sy = im.shape[1] / 1000, im.shape[0] / 562
    rows = []
    for e in enemies:
        p = e.get('point') or [0, 0]
        x, y = p[0] * sx, p[1] * sy
        label = '%s %s' % (e.get('name_ko') or '?', e.get('com2us_id') or '')
        dr.rectangle([x - 6, y - 50, x + 22 * len(label), y - 6], fill=(0, 0, 0))
        dr.text((x, y - 50), label, font=FONT, fill=(255, 230, 0))
        rows.append({'point': p, 'cid': e.get('com2us_id'), 'name': e.get('name_ko')})
    named.save(folder / (base + '-named.jpg'), quality=85)
    rec = {'account': acc, 'match': match, 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'file': '%s/%s.jpg' % (acc, base),
           'enemies': rows, 'bars': len(enemy_bars(im)), 'draft': draft_ids(acc, match)}
    with open(LOG, 'a', encoding='utf8') as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + '\n')
    print(time.strftime('%H:%M:%S'), acc, match[:8], 'saved', len(rows), 'named:', ', '.join(r['name'] or '?' for r in rows), flush=True)


done = {}       # (acc, match) -> number of named enemies captured
if LOG.exists():
    for l in LOG.read_text(encoding='utf8').splitlines():
        try:
            d = json.loads(l); done[(d['account'], d['match'])] = max(done.get((d['account'], d['match']), 0), sum(1 for e in d['enemies'] if e.get('cid')))
        except (ValueError, KeyError):
            pass
print(time.strftime('%H:%M:%S'), 'enemy capture start; already', len(done), flush=True)
while True:
    for acc in ACCOUNTS:
        try:
            live = json.loads((ROOT / 'data-runtime' / ('wa-threat-live-%s.json' % acc)).read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        match = str(live.get('match') or '')
        if not match or 'replay' in match or time.time() - float(live.get('at') or 0) > 20:
            continue
        enemies = live.get('enemies') or []
        named = sum(1 for e in enemies if e.get('com2us_id'))
        prev = done.get((acc, match))
        if prev is not None and (prev >= 4 or named <= prev):
            continue
        if len(enemies) < 4:
            continue
        im = grab(acc)
        if len(enemy_bars(im)) < 4:
            continue
        save(acc, match, im, enemies)
        done[(acc, match)] = named
    time.sleep(.5)
