"""Independent check of replay pick names (2026-11-30 18:40, user: 리플레이 데이터 이름 검증, 순서대로 진행).

Replay picks come from the match-info popup portraits. The skill banners in the recording are an independent source:
OCR the banner text and match it against the skill names of EVERY monster (not only the replay's picks). A banner
naming a skill of a monster that is not among the replay's 8 fielded picks points to a misread pick.
Only banners the recording analysis did not identify are read (identified ones already matched a pick).
Output: data-runtime/replay-pick-verify.json + summary. Usage: verify_replay_picks.py [N recordings, default 40]
"""
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rta_local.skill_banner import read, best_match  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 40
KB = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
NAMES = {}
for cid, m in KB.items():
    for s in m.get('skills', []):
        if s.get('name_ko') and not s.get('passive') and len(s['name_ko']) >= 3:
            NAMES['%s:%s' % (cid, s['slot'])] = s['name_ko']
nm = lambda c: (KB.get(str(c)) or {}).get('name_ko') or str(c)

recs = [json.loads(l) for l in (ROOT / 'data-runtime/replay-focus.jsonl').read_text(encoding='utf8').splitlines() if l.strip()]
recs = [r for r in recs if r.get('layout_ok')]
ident = defaultdict(set)
for l in (ROOT / 'data-runtime/replay-actions.jsonl').read_text(encoding='utf8').splitlines():
    a = json.loads(l)
    ident[a['key']].add(round(a['t'], 2))
random.seed(11)
sample = random.sample([r for r in recs if r['key'] in ident], min(N, len(recs)))
out, foreign = {}, Counter()
for r in sample:
    fielded = {str(p['cid']) for s in ('left', 'right') for p in r[s] if p.get('cid') and not p.get('banned')}
    fam = {c[:-1] for c in fielded}
    hits = Counter()
    log = ROOT / 'data-runtime/replay-rec' / (r['key'] + '.jsonl')
    for l in log.read_text(encoding='utf8').splitlines():
        if '"banner"' not in l or '"file"' not in l:
            continue
        b = json.loads(l)
        if round(b['t'], 2) in ident[r['key']]:
            continue
        try:
            img = Image.open(ROOT / 'qa-native/replay-rec' / r['key'] / b['file'])
            m = best_match(read(img, b['box']), NAMES)
        except Exception:
            continue
        if m and m[1] >= 0.9:
            cid = m[0].split(':')[0]
            if cid[:-1] not in fam:
                hits[cid] += 1
    strong = {c: k for c, k in hits.items() if k >= 2}
    out[r['key']] = {'fielded': sorted(fielded), 'foreign': strong}
    for c in strong:
        foreign[nm(c)] += 1
    print(r['key'][:8], 'foreign skill banners:', {nm(c): k for c, k in strong.items()} or '-', flush=True)
(ROOT / 'data-runtime/replay-pick-verify.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf8')
bad = sum(1 for v in out.values() if v['foreign'])
print('recordings checked %d, with >=2 banners of a monster not among the picks: %d (%.0f%%)' % (len(out), bad, 100 * bad / max(1, len(out))))
print('foreign monsters:', foreign.most_common(15))
