"""How much of the turn rope (timer bar) is used before our skill / target input (2026-11-30, user: 밧줄 60% 태움).

Reads data-runtime/world-arena-evidence/<match>/NNNN.json+jpg of the last N matches of an account: for frames whose
action is 'skill' or 'target', the timer fill (swmanager.world_arena_screen.combat_timer) is compared with the
fullest fill seen in that match (= a fresh turn). used = 1 - fill/full. Prints p50/p90 per action.
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/rope_usage.py [account2] [matches=8]
"""
import glob
import json
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from swmanager.world_arena_screen import combat_timer  # noqa: E402

acc = sys.argv[1] if len(sys.argv) > 1 else 'account2'
M = int(sys.argv[2]) if len(sys.argv) > 2 else 8
dirs = sorted((p for p in glob.glob(str(ROOT / 'data-runtime/world-arena-evidence' / '*')) if os.path.isdir(p)), key=os.path.getmtime)
used = {'skill': [], 'target': []}
n = 0
for d in reversed(dirs):
    js = sorted(glob.glob(os.path.join(d, '*.json')))
    if not js:
        continue
    try:
        if json.load(open(js[0], encoding='utf8')).get('account') != acc or len(js) < 20:
            continue
    except Exception:
        continue
    fills, acts = [], []
    for j in js:
        try:
            rec = json.load(open(j, encoding='utf8'))
        except Exception:
            continue
        if rec.get('stage') != 'turn' or not os.path.exists(j[:-5] + '.jpg'):
            continue
        t = combat_timer(Image.open(j[:-5] + '.jpg').convert('RGB'))
        if not t['present']:
            continue
        fills.append(t['fill'])
        a = rec.get('action') or {}
        if a.get('kind') in used:
            acts.append((a['kind'], t['fill']))
    if not fills:
        continue
    full = max(fills)
    for k, f in acts:
        used[k].append(1 - f / full)
    n += 1
    if n >= M:
        break
for k, v in used.items():
    if v:
        v = sorted(v)
        print('%s %s: rope used p50 %.0f%% p90 %.0f%% max %.0f%% (n=%d, %d matches)' % (
            acc, k, 100 * v[len(v) // 2], 100 * v[int(len(v) * .9)], 100 * v[-1], len(v), n))
