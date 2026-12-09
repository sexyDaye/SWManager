"""Rebuild per-match drafts of Challenge / SWC matches from evidence frames (read-only).

2026-11-21: challenge records before note_draft (2026-11-20 late) carry no draft, so the
draft engine could not learn from them. Each evidence JSON holds the frame and the
session's current match id; ban frames give our 5 and their 5, leader frames give our
remaining 4 (their ban). Results come from data-runtime/<mode>/managed-accountN.json.

Output: data-runtime/<mode>/draft-history.jsonl (one line per finished match, overwritten).
Usage: python tools/rebuild_mode_drafts.py challenge [days...]
"""
import ctypes
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def low_priority():
    try:  # IDLE_PRIORITY_CLASS: never compete with live turns
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x40)
    except Exception:
        pass


def rebuild(mode, days=None):
    base = ROOT / 'data-runtime' / mode
    rows = []
    for acc in ('account1', 'account2', 'account3'):
        try:
            rec = json.loads((base / f'managed-{acc}.json').read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        results = {m['id']: m for m in rec.get('matches', []) if m.get('result') in ('victory', 'defeat', 'draw')}
        drafts = {}
        folder = base / 'evidence' / acc
        for dayfolder in sorted(folder.glob('*')):
            if days and dayfolder.name not in days:
                continue
            for p in dayfolder.glob('*.json'):
                try:
                    text = p.read_text(encoding='utf8')
                except OSError:
                    continue
                if '"stage": "ban"' not in text and '"stage": "leader"' not in text:
                    continue
                try:
                    j = json.loads(text)
                except ValueError:
                    continue
                f = j.get('frame') or {}
                cur = (j.get('session') or {}).get('current') or {}
                mid = cur.get('id')
                if not mid or not f.get('verified'):
                    continue
                d = drafts.setdefault(mid, {})
                if f.get('stage') == 'ban' and len(f.get('own') or []) == 5:
                    d['own'] = list(f['own'])
                    # 2026-11-21: the selected ban hides its portrait identity;
                    # keep every slot identity seen in this match (any frame order).
                    slots = d.setdefault('_slots', {})
                    for slot, x in (f.get('monster_ids') or {}).items():
                        if x:
                            slots[slot] = str(x)
                    for e in cur.get('draft', {}).get('sequence', []) or []:
                        if e.get('side') == 'opp' and e.get('id'):
                            slots.setdefault(e['slot'], str(e['id']))
                    if f.get('selected_ban'):
                        d['_ban_slot'] = f['selected_ban']
                elif f.get('stage') == 'leader' and f.get('remaining'):
                    d['remaining'] = list(f['remaining'])
                    if f.get('selected_leader'):
                        d['leader'] = f['selected_leader']
        for found in drafts.values():
            slots = found.pop('_slots', {})
            ban_slot = found.pop('_ban_slot', None)
            opp = [slots.get(f'opponent:{i}') for i in range(5)]
            if all(opp):
                found['opponent'] = opp
            if ban_slot in slots:
                found['our_ban'] = slots[ban_slot]
        for mid, m in results.items():
            d = dict(m.get('draft') or {})
            for k, v in drafts.get(mid, {}).items():
                if not d.get(k):
                    d[k] = v
            if d.get('own') and d.get('remaining'):
                d.setdefault('their_ban', next((x for x in d['own'] if x not in d['remaining']), None))
            if not d.get('own'):
                continue
            rows.append({'account': acc, 'id': mid, 'day': m.get('day'), 'result': m['result'], 'draft': d})
    out = base / 'draft-history.jsonl'
    tmp = out.with_suffix('.tmp')
    tmp.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf8')
    tmp.replace(out)
    return out, rows


if __name__ == '__main__':
    low_priority()
    mode = sys.argv[1] if len(sys.argv) > 1 else 'challenge'
    out, rows = rebuild(mode, set(sys.argv[2:]) or None)
    full = sum(1 for r in rows if r['draft'].get('opponent') and r['draft'].get('remaining'))
    print(out, len(rows), 'matches,', full, 'with both teams')
