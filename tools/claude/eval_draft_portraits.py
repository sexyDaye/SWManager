"""Replay ban-stage frames through the opponent portrait matcher with / without the seen references (design 34 R1).

For every ban record from --since (days NOT used by harvest_draft_portraits --until), the last ban evidence frame is
re-read for all five opponent slots. Truth set = ids named at the ban stage (live) + ids the battle named (>= 3 rows).
Reports per mode: records with 5/5 named, slots named, slots named outside the truth set (wrong), ms per slot.
  .venv\\Scripts\\python.exe -X utf8 tools\\claude\\eval_draft_portraits.py --since 2026-11-30
"""
import glob
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools' / 'claude'))
import harvest_draft_portraits as H  # noqa: E402
from swmanager.world_arena_adapter import OPP, OPP_ALTERNATE  # noqa: E402


def main():
    since = sys.argv[sys.argv.index('--since') + 1].replace('-', '') if '--since' in sys.argv else '00000000'
    recs = []
    for f in sorted(glob.glob(str(H.RT / 'draft-reasons' / '*.jsonl'))):
        if Path(f).stem[:8] < since:
            continue
        for line in open(f, encoding='utf-8'):
            j = json.loads(line)
            if j['kind'] == 'ban':
                recs.append(j)
    bids = H.battle_ids()
    import rta_local.portrait as P
    results = {}
    for mode in ('icons only', 'icons + seen'):
        P.SEEN_REFS = mode != 'icons only'
        P._dense_refs.cache_clear()
        dense = P.DenseCatalogPortraits(ROOT / 'data-reference' / 'swarfarm')
        full5 = named = wrong = slots = n = 0
        spent = 0.0
        for j in recs:
            live = {s['slot']: s['id'] for s in j.get('slots') or () if s.get('id')}
            truth = set(live.values()) | {c for c, k in (bids.get(j['match_id']) or {}).items() if k >= 3}
            jpg = H.ban_frame(j['match_id'])
            if jpg is None or len(live) < 2:
                continue
            best = None
            for boxes in (OPP, OPP_ALTERNATE):
                cs = H.crops(jpg, boxes)
                hits = sum(dense.identify(np.ascontiguousarray(cs[int(s.split(':')[1])])) == c for s, c in live.items())
                if best is None or hits > best[0]:
                    best = (hits, cs)
            n += 1
            got = []
            for c in best[1]:
                t0 = time.perf_counter()
                got.append(dense.identify(np.ascontiguousarray(c)))
                spent += time.perf_counter() - t0
            slots += 5
            ok = [g for g in got if g]
            named += len(ok)
            wrong += sum(1 for g in ok if g not in truth)
            full5 += len(set(ok)) == 5
        results[mode] = (n, full5, named, wrong, slots, 1000 * spent / max(1, slots))
        print('%-14s records %d | 5/5 named %d (%.1f%%) | slots named %d/%d (%.1f%%) | wrong %d (%.1f%% of named) | %.0f ms/slot' % (
            mode, n, full5, 100 * full5 / max(1, n), named, slots, 100 * named / max(1, slots), wrong,
            100 * wrong / max(1, named), results[mode][5]))
    return results


if __name__ == '__main__':
    main()
