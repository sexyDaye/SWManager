"""Store a Lucksack capture taken in the built-in browser (design 34 §1, 2026-12-02).

The page script packs one rank group per text ('S|..' summary, 'A|..' against, 'W|..' with; rates per-mille, games /10,
tools/build_meta_stats.parse_packed format) and copies it to the clipboard. This reads the clipboard, checks the length
and digit sum printed by the page, and writes data-reference/<folder>/{packed.txt,stats.json,meta.json}.
  .venv\\Scripts\\python.exe -X utf8 tools\\claude\\import_lucksack.py <folder> <rank> <length> <digitsum>
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.build_meta_stats import build, parse_packed  # noqa: E402

RANKS = {'102': 'Guardian (All)', '103': 'Punisher 2+3'}


def main():
    folder, rank, length, digits = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    text = subprocess.run(['powershell', '-NoProfile', '-Command', 'Get-Clipboard -Raw'], capture_output=True,
                          timeout=60).stdout.decode('utf-8', 'replace').strip().replace('\r\n', '\n')
    got_digits = sum(int(c) for c in text if c.isdigit())
    if len(text) != length or got_digits != digits:
        sys.exit('mismatch: length %d/%d digits %d/%d' % (len(text), length, got_digits, digits))
    out = ROOT / 'data-reference' / folder
    out.mkdir(parents=True, exist_ok=True)
    (out / 'packed.txt').write_text(text, encoding='utf-8')
    import time
    fetched = time.strftime('%Y-%m-%dT%H:%M:%S')
    source = 'https://api.lucksack.gg season 39, rank group %s = %s (summary + solo top 100, >=100 games; 314 monsters: ' \
             'our three pools + opponents met + replay picks)' % (rank, RANKS.get(rank, rank))
    stats = build(parse_packed(text, fetched=fetched, source=source))
    (out / 'stats.json').write_text(json.dumps(stats, ensure_ascii=False), encoding='utf-8')
    (out / 'meta.json').write_text(json.dumps({'source': source, 'fetched': fetched, 'rank': rank}, ensure_ascii=False,
                                              indent=1), encoding='utf-8')
    print(out, 'summary', len(stats['summary']), 'against', sum(map(len, stats['against'].values())),
          'with', sum(map(len, stats['with'].values())))


if __name__ == '__main__':
    main()
