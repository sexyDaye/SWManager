"""Rune set demand estimate (user 2026-11-13, option 1).

Monster -> rune set leaning is an ESTIMATE from common RTA builds (not measured
rune data). S=신속 V=폭주 D=절망 O=기타(의지·맹공·격노·흡혈·봉인·무형 등).
Own demand: weighted by the account's real World Arena picks (since 11-06).
Guardian demand: weighted by season-39 Guardian pick rate (lucksack, top 45).
"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEAN = {  # id: {set: share}
    '28915': {'V': .6, 'O': .4}, '19215': {'S': .6, 'V': .4}, '15712': {'S': .6, 'V': .4},
    '35915': {'O': .6, 'V': .4}, '16611': {'V': .7, 'O': .3}, '16615': {'S': .5, 'V': .5},
    '28613': {'S': .5, 'V': .5}, '16813': {'V': .6, 'D': .4}, '21214': {'V': .5, 'D': .5},
    '35913': {'O': .6, 'V': .4}, '16613': {'S': .7, 'V': .3}, '18611': {'V': .7, 'O': .3},
    '30415': {'O': .7, 'V': .3}, '21815': {'D': .6, 'V': .4}, '26911': {'V': .6, 'O': .4},
    '14414': {'V': .6, 'D': .4}, '13812': {'S': .7, 'V': .3}, '19714': {'S': .5, 'V': .5},
    '21414': {'S': .5, 'V': .5}, '17014': {'V': .5, 'S': .5}, '16115': {'O': .7, 'V': .3},
    '32915': {'O': .7, 'V': .3}, '18314': {'S': .6, 'V': .4}, '20714': {'V': .5, 'D': .5},
    '13811': {'V': .6, 'D': .4}, '23115': {'O': .6, 'V': .4}, '23711': {'S': .5, 'V': .5},
    '31112': {'S': .5, 'V': .5}, '21112': {'O': .6, 'V': .4}, '16811': {'O': .5, 'V': .5},
    '16612': {'O': .7, 'V': .3}, '14512': {'V': .5, 'D': .5}, '26113': {'O': .6, 'V': .4},
    '25313': {'O': .6, 'V': .4}, '15713': {'O': .6, 'V': .4}, '15715': {'O': .6, 'V': .4},
    '15714': {'S': .6, 'V': .4}, '21415': {'S': .5, 'D': .5}, '21811': {'V': .6, 'D': .4},
    '19712': {'O': .6, 'V': .4}, '33312': {'V': .6, 'O': .4}, '31315': {'S': .5, 'V': .5},
    '30512': {'S': .5, 'D': .5}, '26313': {'S': .6, 'V': .4}, '20512': {'D': .6, 'V': .4},
    '30713': {'V': .6, 'O': .4}, '24214': {'V': .6, 'O': .4}, '16812': {'V': .6, 'O': .4},
    '22611': {'V': .6, 'O': .4}, '25011': {'S': .6, 'D': .4}, '22211': {'V': .6, 'O': .4},
    '21115': {'S': .5, 'D': .5}, '24011': {'O': .6, 'V': .4}, '16815': {'V': .6, 'O': .4},
    '16614': {'V': .6, 'O': .4}, '27214': {'S': .6, 'V': .4}, '17913': {'O': .6, 'V': .4},
    '31311': {'S': .5, 'V': .5}, '26315': {'S': .6, 'V': .4}, '34615': {'V': .6, 'O': .4},
    '28611': {'S': .6, 'V': .4}, '30012': {'S': .6, 'V': .4},
}
SETS = [('S', '신속'), ('V', '폭주'), ('D', '절망'), ('O', '기타')]


def demand(weights):
    total = {k: 0.0 for k, _ in SETS}; covered = 0.0
    for m, w in weights.items():
        lean = LEAN.get(m)
        if not lean:
            continue
        covered += w
        for k, v in lean.items():
            total[k] += w * v
    return {k: (v / covered if covered else 0) for k, v in total.items()}


def main():
    cat = json.load(open(ROOT / 'data-reference/swarfarm/catalog.json', encoding='utf8'))['monsters']
    own = json.load(open(ROOT / 'data-runtime/world-arena-own-stats.json', encoding='utf8'))
    meta = json.load(open(ROOT / 'data-reference/lucksack-s39/stats.json', encoding='utf8'))['summary']
    top = dict(sorted(((m, v['pick_rate']) for m, v in meta.items()), key=lambda x: -x[1])[:45])
    guardian = demand(top)
    out = {'guardian': guardian, 'since': own.get('since'), 'accounts': {}}
    for acc, v in sorted(own['accounts'].items()):
        picks = {m: n for m, (n, w) in v['monsters'].items()}
        roster = list(picks)
        need = {k: 0.0 for k, _ in SETS}
        for m in roster:
            for k, x in LEAN.get(m, {}).items():
                need[k] += x
        overlap = sum(p for m, p in top.items() if m in picks) / sum(top.values())
        out['accounts'][acc] = {
            'share': demand(picks), 'sets_needed': need, 'roster': len(roster),
            'meta_overlap': overlap,
            'monsters': [(m, cat.get(m, {}).get('element'), cat.get(m, {}).get('name'), picks[m], v['monsters'][m][1], LEAN.get(m))
                         for m in sorted(picks, key=lambda x: -picks[x])],
        }
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
