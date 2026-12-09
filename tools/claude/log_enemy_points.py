"""2026-11-27: sample 옥절 live threat file and print each new (match, uid) enemy point + id once (position-ID check)."""
import json, time
from pathlib import Path
LIVE = Path(__file__).resolve().parents[2] / 'data-runtime' / 'wa-threat-live-account2.json'
seen = {}
end = time.time() + 1500
while time.time() < end:
    try:
        d = json.loads(LIVE.read_text(encoding='utf8'))
        for e in d.get('enemies') or []:
            k = (d.get('match'), e.get('uid'))
            v = (tuple(round(x) for x in e.get('point') or ()), e.get('com2us_id'))
            if seen.get(k) != v:
                seen[k] = v
                print(time.strftime('%H:%M:%S'), d.get('match', '')[:8], 'turn', d.get('turn'), (e.get('uid') or '')[-7:], e.get('id'), v[0], v[1], e.get('name_ko'), flush=True)
    except Exception:
        pass
    time.sleep(0.5)
