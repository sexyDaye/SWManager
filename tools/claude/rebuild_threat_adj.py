"""Rebuild 옥절's learned enemy threat corrections without misnamed matches (2026-11-30 18:05, user: 천 건 이상
분석했는데 이름이 틀렸다 -> 전수 검수·재계산, "Yes, start").

1. Matches: every 옥절 (outcome account) match log with a result, oldest first.
2. Excluded: data-runtime/enemy-id-audit.json (tools/claude/audit_enemy_ids.py) status 'bad' (a skill-casting enemy
   was never named) or >= 10% of named enemy rows naming a monster the opponent did not draft (ban screen).
   Matches before ban-screen records exist (11-25 / early 11-26) cannot be checked and are kept ('unverified').
3. Replays rta_local.match_review.review + apply on a fresh corrections copy (same code as live learning):
   threat_adj (auto) and calibration. Manual entries: their source match (8-hex id in the note) is checked against
   the audit; the reviewer value is kept unless its source match is excluded.
Default: dry run, prints current vs rebuilt. --apply writes data-reference/power-corrections.json (backup first).
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/rebuild_threat_adj.py [--apply]
"""
import json
import re
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rta_local import match_review as MR  # noqa: E402
from rta_local.weights import outcome_accounts  # noqa: E402

WRONG_SHARE = 0.10


def excluded_matches(audit):
    out = {}
    for mid, v in audit.items():
        if v.get('status') == 'bad':
            out[mid] = 'confirmed misread ' + ','.join(v['misread'])
            continue
        if not v.get('ban_diff'):
            continue
        rows = [json.loads(l) for l in open(ROOT / 'data-runtime/wa-matchlog' / (mid + '.jsonl'), encoding='utf8')
                if l.strip()]
        cnt = Counter(str(e['cid']) for r in rows for e in (r.get('enemies') or ()) if e.get('cid'))
        tot = sum(cnt.values())
        share = sum(cnt[c] for c in v['ban_diff']) / tot if tot else 0
        if share >= WRONG_SHARE:
            out[mid] = 'undrafted name %.0f%% of rows (%s)' % (100 * share, ','.join(v['ban_diff']))
    return out


def main(apply=False):
    audit = json.loads((ROOT / 'data-runtime/enemy-id-audit.json').read_text(encoding='utf8'))['matches']
    bad = excluded_matches(audit)
    keep_acc = set(outcome_accounts())
    logs = []
    for mid, v in audit.items():
        if v.get('account') in keep_acc and v.get('result') in ('victory', 'defeat'):
            path = ROOT / 'data-runtime/wa-matchlog' / (mid + '.jsonl')
            lines = MR.load_lines(path)                      # same loader as live learning
            at = next((l.get('at') for l in lines if isinstance(l, dict) and l.get('at')), 0) or 0
            logs.append((at, mid, lines))
    logs.sort()
    current = MR.load_corrections()
    fresh = {'schema': current.get('schema'), 'threat_adj': {}, 'calibration': {'a': 0.0, 'b': 1.0, 'n': 0},
             'matches': [], 'category_mult': current.get('category_mult', {})}
    used = skipped = unverified = 0
    for at, mid, lines in logs:
        if mid in bad:
            skipped += 1
            continue
        if audit[mid].get('ban_ids') is None:
            unverified += 1
        try:
            rv = MR.review(lines)
        except Exception as exc:  # an old log format
            print('review failed', mid[:8], exc)
            continue
        if not rv or rv['snapshots'] < 3 or rv['result'] not in ('victory', 'defeat', 'draw'):
            continue                                         # same filter as on_match_finished
        rv['match'] = mid
        MR.apply(rv, fresh)
        used += 1
    # manual reviewer entries: keep unless their source match is excluded
    manual_out = []
    for cid, cur in current.get('threat_adj', {}).items():
        if not cur.get('manual'):
            continue
        srcs = re.findall(r'\b([0-9a-f]{8})\b', cur['manual'])
        hit = [s for s in srcs if any(m.startswith(s) for m in bad)]
        if hit:
            manual_out.append((cid, cur.get('name'), hit))
            continue
        fresh['threat_adj'][cid] = dict(cur, n=(fresh['threat_adj'].get(cid) or {}).get('n', cur.get('n', 0)))
    print('옥절 matches: %d used, %d excluded as misnamed, %d unverifiable (kept)' % (used, skipped, unverified))
    print('manual corrections whose source match is misnamed (dropped to the rebuilt value):')
    for cid, nm, hit in manual_out:
        print('  %s %s src %s' % (cid, nm, hit))
    diffs = []
    for cid in set(current.get('threat_adj', {})) | set(fresh['threat_adj']):
        a = (current['threat_adj'].get(cid) or {}).get('value', 0.0)
        b = (fresh['threat_adj'].get(cid) or {}).get('value', 0.0)
        nm = (fresh['threat_adj'].get(cid) or current['threat_adj'].get(cid) or {}).get('name', cid)
        diffs.append((abs(a - b), cid, nm, a, b))
    diffs.sort(reverse=True)
    print('largest changes (current -> rebuilt):')
    for d, cid, nm, a, b in diffs[:25]:
        if d < 0.5:
            break
        print('  %-10s %-14s %6.2f -> %6.2f' % (cid, nm, a, b))
    print('calibration current', current.get('calibration'), 'rebuilt', fresh['calibration'])
    out = ROOT / 'data-runtime/threat-adj-rebuild.json'
    out.write_text(json.dumps({'built': time.strftime('%Y-%m-%d %H:%M'), 'excluded': bad, 'rebuilt': fresh},
                              ensure_ascii=False, indent=1), encoding='utf8')
    if apply:
        path = MR.CORRECTIONS
        shutil.copy(path, str(path) + '.bak-' + time.strftime('%Y%m%d-%H%M') + '-rebuild')
        fresh['matches'] = current.get('matches', [])
        fresh['updated'] = time.strftime('%Y-%m-%d %H:%M:%S')
        fresh['rebuild_note'] = ('2026-11-30 rebuild without %d misnamed 옥절 matches (tools/claude/rebuild_threat_adj.py)'
                                 % skipped)
        MR.save(fresh)
        print('applied ->', path)


if __name__ == '__main__':
    from rta_local.weights import corrections_frozen
    if '--apply' in sys.argv and corrections_frozen():
        sys.exit('threat_adj frozen (design 33, learning.corrections_frozen) — dry run only')
    main('--apply' in sys.argv)
