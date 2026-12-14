"""Special League statistics from a Lucksack capture (design 43 §7, 2026-12-14).

Input: the JSON captured in the built-in browser from lucksack.gg/ko/monsters/solo|duo?season=<id>
({season, fetched, solo: [{rank, slug, alt, icon, cells}], duo: [{rank, slugs, icons, picks, wr}]}).
Monsters are named by their icon file (= SWARFARM image_filename); several monsters can share an icon
(unawakened/awakened, 2nd awakening), the slug's '-2a' and the awakened obtainable row decide.

Writes data-reference/special-league/<tag>-lucksack.json (every monster) and <tag>-duo.json (pairs).
Usage: python -X utf8 tools/build_sl_stats.py <capture.json> s35sl "S35 SL (20-star battle, about 2025-12 ~ 2026-01)"
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data-reference' / 'special-league'


def snapshot_monsters():
    snaps = sorted((ROOT / 'data-reference/swarfarm/snapshots').glob('*/monsters.json'))
    if not snaps:
        raise SystemExit('no SWARFARM snapshot (data-reference/swarfarm/snapshots/*/monsters.json)')
    return json.loads(snaps[-1].read_text(encoding='utf-8'))


def resolver(rows):
    by_icon = {}
    for r in rows:
        if r.get('image_filename') and r.get('com2us_id'):
            by_icon.setdefault(r['image_filename'], []).append(r)

    def resolve(icon, slug):
        cands = by_icon.get(icon) or []
        if not cands:
            return None
        two = (slug or '').endswith('-2a')
        pick = [r for r in cands if r.get('obtainable')] or cands
        level = 2 if two else 1
        exact = [r for r in pick if r.get('awaken_level') == level] or [r for r in pick if r.get('awaken_level', 0) >= 1] or pick
        exact.sort(key=lambda r: (-(r.get('awaken_level') or 0), r['com2us_id']))
        return exact[0]
    return resolve


def twins(rows):
    """Collab and renamed versions are one monster to Lucksack (Megumi 30512 = Tetsuya 31112): same skill group,
    element and awakening. Returns {com2us id: [other ids]} so the stats reach whichever version an account owns."""
    groups = {}
    for r in rows:
        if r.get('obtainable') and (r.get('awaken_level') or 0) >= 1 and r.get('skill_group_id'):
            groups.setdefault((r['skill_group_id'], r['element'], r['awaken_level']), []).append(str(r['com2us_id']))
    return {i: [j for j in g if j != i] for g in groups.values() if len(g) > 1 for i in g}


def pct(text):
    return float(str(text).split('\n')[0].replace('%', '').replace(',', '').strip()) / 100


def number(text):
    return int(str(text).replace(',', '').strip())


def build(capture, tag, season):
    raw = json.loads(Path(capture).read_text(encoding='utf-8'))
    rows = snapshot_monsters()
    resolve = resolver(rows)
    alias = twins(rows)
    stars = json.loads((DATA / 'natural-stars.json').read_text(encoding='utf-8'))['stars']
    solo, missing = {}, []
    for row in raw['solo']:
        m = resolve(row['icon'], row['slug'])
        if m is None:
            missing.append(row['slug'])
            continue
        cid = str(m['com2us_id'])
        c = row['cells']   # name, picks, pick rate, win rate (+delta), ban rate, first pick rate
        if cid in solo:
            continue
        solo[cid] = {'rank': int(row['rank']), 'ko': c[0], 'slug': row['slug'], 'picks': number(c[1]),
                     'pick_rate': pct(c[2]), 'win_rate': pct(c[3]), 'ban_rate': pct(c[4]),
                     'first_pick_rate': pct(c[5]), 'stars': stars.get(cid)}
    aliases = {t: cid for cid in solo for t in alias.get(cid, ()) if t not in solo}
    total = max((r['picks'] / r['pick_rate'] for r in solo.values() if r['pick_rate'] > .05), default=None)
    pairs = {}
    for row in raw.get('duo') or []:
        ids = [resolve(i, s) for i, s in zip(row['icons'], row['slugs'])]
        if None in ids or len(ids) != 2:
            missing.append('+'.join(row['slugs']))
            continue
        a, b = sorted(str(m['com2us_id']) for m in ids)
        pairs['%s|%s' % (a, b)] = {'picks': number(row['picks']), 'win_rate': pct(row['wr'])}
    head = {'source': 'https://lucksack.gg/ko/monsters/solo?season=%s' % raw.get('season'), 'season': season,
            'fetched': (raw.get('fetched') or '')[:10]}
    (DATA / ('%s-lucksack.json' % tag)).write_text(json.dumps(
        {**head, 'matches': round(total / 2) if total else None,
         'note': 'Lucksack free view, every monster by picks; rates per team (a match has two teams)',
         'aliases': aliases, 'monsters': solo}, ensure_ascii=False, indent=1), encoding='utf-8')
    (DATA / ('%s-duo.json' % tag)).write_text(json.dumps(
        {**head, 'source': head['source'].replace('/solo', '/duo'),
         'note': 'pairs on the same team, >= ~200 picks; key = sorted com2us ids',
         'pairs': pairs}, ensure_ascii=False, indent=0), encoding='utf-8')
    return len(solo), len(pairs), missing


if __name__ == '__main__':
    n, p, miss = build(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else sys.argv[2])
    print('monsters', n, 'pairs', p, 'unresolved', len(miss), miss[:20])
