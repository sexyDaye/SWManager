"""Design 43: com2us_id -> natural star grade table for the Special League 20-star draft.

The SWARFARM snapshot is not committed (.gitignore); this writes the small table that is.
Usage: .venv/Scripts/python.exe tools/build_natural_stars.py [snapshot_dir]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(snapshot):
    rows = json.loads((Path(snapshot) / 'monsters.json').read_text(encoding='utf-8'))
    table = {}
    for r in rows:
        cid, stars = r.get('com2us_id'), r.get('natural_stars')
        if not cid or not isinstance(stars, int):
            continue
        # Unobtainable story/variant rows can reuse an id; keep the obtainable value.
        if str(cid) in table and not r.get('obtainable', True):
            continue
        table[str(cid)] = stars
    return table


def main():
    snaps = sorted((ROOT / 'data-reference/swarfarm/snapshots').iterdir())
    snapshot = Path(sys.argv[1]) if len(sys.argv) > 1 else snaps[-1]
    table = build(snapshot)
    out = ROOT / 'data-reference/special-league/natural-stars.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({'source': 'swarfarm ' + snapshot.name, 'stars': dict(sorted(table.items()))},
                              ensure_ascii=False, indent=0), encoding='utf-8')
    print(out, len(table))


if __name__ == '__main__':
    main()
