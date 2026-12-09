"""Remaining problems of the Korean skill capture after all passes (design 24 ③).

Unlike merge_skill_ko's raw report (every row, old ones included), a monster counts as a problem
only when no row of it ended well: unmatched names never matched, KB entries whose final Korean
skills are missing/short/bad-named, and max-cooldown disagreements in the final data.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import merge_skill_ko as m  # noqa: E402


def bad(name):
    return not name.strip() or len(name) > 22 or bool(re.search(r'[.%]|^L[vV]|쿨타임', name))


def report():
    rows = m.catalog()
    kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
    ko = json.loads(m.DST.read_text(encoding='utf8'))['monsters']
    ok, failed = set(), {}
    for path in sorted(m.SRC.glob('*.jsonl')):
        if path.name.startswith('test'):
            continue
        for line in path.read_text(encoding='utf8').splitlines():
            r = json.loads(line)
            key = (r['element'], r['name_ko'])
            if m.match(rows, r['element'], r.get('stats') or []):
                ok.add(key)
            elif r['name_ko'] and '진화' not in r['name_ko']:
                failed[key] = r.get('stats')
    unmatched = {k: v for k, v in failed.items() if k not in ok}
    short, names, cds = [], [], []
    for cid, e in ko.items():
        kbs = (kb.get(cid) or {}).get('skills', [])
        if len(e['skills']) < len(kbs):
            short.append((cid, e['name'], e['name_ko'], len(kbs), len(e['skills'])))
        names += [(cid, e['name_ko'], s['slot'], s['name_ko']) for s in e['skills'] if bad(s['name_ko'])]
        for s in e['skills']:
            k = next((x for x in kbs if x['slot'] == s['slot']), {})
            if s.get('max_cooldown') and k.get('cooldown') and s['max_cooldown'] != k['cooldown']:
                cds.append((cid, e['name_ko'], s['slot'], k['cooldown'], s['max_cooldown']))
    return {'ko_monsters': len(ko), 'unmatched': unmatched, 'short': short, 'bad_names': names, 'cooldown': cds}


if __name__ == '__main__':
    r = report()
    print('ko monsters', r['ko_monsters'])
    for k in ('unmatched', 'short', 'bad_names', 'cooldown'):
        items = list(r[k].items()) if isinstance(r[k], dict) else r[k]
        print(k, len(items))
        for x in items[:40]:
            print('  ', x)
