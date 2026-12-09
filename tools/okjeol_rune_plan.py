"""World Arena rune swap plan for 옥절 from a SWEX export (read-only; writes a Markdown table only).

2026-12-06 user: "11-24 파일로 해" — rune upgrades are the one lever that raises real strength within the two weeks
left in the season (docs/okjeol/punisher3-goal-20261206.md, step C). The export holds a login session key, so it is
read in place and never copied into the project.

Rules (conservative, so the plan never changes how a monster plays):
- Same slot, same rune set, same main stat (slots 2/4/6) as the World Arena rune it replaces — set bonuses and the
  build archetype stay as they are.
- Candidates: 6-star or ancient runes at +12 or higher that are not in any World Arena loadout (World Arena runes
  are a separate loadout, so a rune worn by a normal monster may be used; one rune serves one World Arena monster).
- Never worse than now: crit rate >= min(now, 100) when now >= 60, accuracy >= now - 3 when now >= 30,
  resistance >= now - 5, HP/ATK/DEF >= 97% of now, crit damage >= now - 5.
- Goal: highest speed; ties broken by resistance, then HP.
- Monsters are planned in order of 옥절 usage (wa_audit/logs/okjeol/matches.csv since 11-26); a rune taken by an
  earlier monster is not offered again. Leo (speed cap at low speed) is skipped.

Usage: python -X utf8 tools/okjeol_rune_plan.py <export.json> [--top N] [--relaxed]
Writes docs/okjeol/rune-plan-<date>.md.
"""
import collections
import csv
import datetime
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from okjeol_builds import SETS, STAT_KO, low_priority, rune_text, totals  # noqa: E402

SKIP = {'Leo', '레오'}


def usage_order():
    rows = list(csv.DictReader(open(os.path.join(ROOT, 'wa_audit', 'logs', 'okjeol', 'matches.csv'), encoding='utf-8-sig')))
    c = collections.Counter()
    for r in rows:
        for m in set(filter(None, r['our_picks'].split('/'))):
            c[m] += 1
    return c


RELAXED = False


def ok(new, cur):
    if RELAXED:
        # Trade-off view (user decides): HP/ATK/DEF down to 90%, resistance -10, crit damage -10; crit rate kept.
        return ((cur['cr'] < 60 or new['cr'] >= min(cur['cr'], 100)) and (cur['acc'] < 30 or new['acc'] >= cur['acc'] - 3)
                and new['res'] >= cur['res'] - 10 and new['cd'] >= cur['cd'] - 10
                and all(new[k] >= .90 * cur[k] for k in ('hp', 'atk', 'def')))
    if cur['cr'] >= 60 and new['cr'] < min(cur['cr'], 100):
        return False
    if cur['acc'] >= 30 and new['acc'] < cur['acc'] - 3:
        return False
    if new['res'] < cur['res'] - 5 or new['cd'] < cur['cd'] - 5:
        return False
    return all(new[k] >= .97 * cur[k] for k in ('hp', 'atk', 'def'))


def key(s):
    return (s['spd'], min(s['res'], 100), s['hp'])


def plan_unit(unit, current, arts, pool):
    """Coordinate ascent over the six slots; returns (runes, stats)."""
    best = list(current)
    cur_stats, _ = totals(unit, current, arts)
    best_stats = cur_stats
    by_slot = collections.defaultdict(list)
    for r in pool:
        by_slot[r['slot_no']].append(r)
    for _ in range(4):
        improved = False
        for i, old in enumerate(best):
            for cand in by_slot[old['slot_no']]:
                if cand['set_id'] != old['set_id'] or cand['pri_eff'][0] != old['pri_eff'][0] or cand in best:
                    continue
                trial = best[:i] + [cand] + best[i + 1:]
                s, _ = totals(unit, trial, arts)
                if ok(s, cur_stats) and key(s) > key(best_stats):
                    best, best_stats, improved = trial, s, True
        if not improved:
            break
    return best, best_stats, cur_stats


def main(path, top=12):
    d = json.load(open(path, encoding='utf-8'))
    ref = json.load(open(os.path.join(ROOT, 'data-reference', 'usage-builds.json'), encoding='utf-8'))['monsters']
    ko = {int(k): v.get('name_ko') for k, v in ref.items()}
    profile = json.load(open(os.path.join(ROOT, 'profiles', 'rta-local-account2.json'), encoding='utf-8'))
    units = {u['unit_id']: u for u in d['unit_list']}
    runes = {r['rune_id']: r for r in d['runes']}
    arts = {a['rid']: a for a in d['artifacts']}
    for u in d['unit_list']:
        runes.update({r['rune_id']: r for r in u['runes']})
        arts.update({a['rid']: a for a in u['artifacts']})
    wa = collections.defaultdict(list)
    for e in d['world_arena_rune_equip_list']:
        if e['rune_id'] in runes:
            wa[e['occupied_id']].append(runes[e['rune_id']])
    wa_arts = collections.defaultdict(list)
    for e in d['world_arena_artifact_equip_list']:
        if e['artifact_id'] in arts:
            wa_arts[e['occupied_id']].append(arts[e['artifact_id']])
    used = {e['rune_id'] for e in d['world_arena_rune_equip_list']}
    pool = [r for rid, r in runes.items() if rid not in used and r['class'] in (6, 16) and r['upgrade_curr'] >= 12]
    copies = collections.defaultdict(list)
    for u in d['unit_list']:
        copies[str(u['unit_master_id'])].append(u)
    name = lambda m: ko.get(int(m)) or str(m)
    where = lambda r: ('보관함' if not r.get('occupied_id') else
                       f"{name(units[r['occupied_id']]['unit_master_id'])} 착용" if r['occupied_id'] in units else '다른 곳')
    usage = usage_order()
    order = sorted(profile['favorites'], key=lambda m: -usage.get(name(m), 0))
    out, taken = [], set()
    for master in order:
        if len(out) >= top:
            break
        nm = name(master)
        if nm in SKIP or not copies.get(master):
            continue
        u = max(copies[master], key=lambda c: (len(wa.get(c['unit_id'], [])), c['class'], c['unit_level']))
        cur = sorted(wa.get(u['unit_id'], []), key=lambda r: r['slot_no'])
        if len(cur) < 6:
            out.append((nm, usage.get(nm, 0), None, None, None, f'월드아레나 룬 {len(cur)}개 — 빈 칸부터 채워야 함'))
            continue
        avail = [r for r in pool if r['rune_id'] not in taken]
        new, new_s, cur_s = plan_unit(u, cur, wa_arts.get(u['unit_id'], []), avail)
        swaps = [(o, n) for o, n in zip(cur, new) if o['rune_id'] != n['rune_id']]
        taken.update(n['rune_id'] for _, n in swaps)
        out.append((nm, usage.get(nm, 0), cur_s, new_s, swaps, ''))
    day = datetime.date.today().isoformat()
    info = d.get('rtpvp_info') or {}
    L = [f'# 옥절 월드아레나 룬 교체안 {day} (SWEX {datetime.datetime.fromtimestamp(d.get("tvalue", 0)):%Y-%m-%d} 내보내기 기준)', '',
         '> 생성: `tools/okjeol_rune_plan.py` (읽기 전용). 같은 칸·같은 세트·같은 주옵 안에서만 교체, 치확·효적·효저·체공방이 지금보다 '
         '떨어지지 않는 조건에서 속도 최대. 월드아레나 장착은 일반 장착과 따로라 일반 몬스터가 끼고 있는 룬도 쓸 수 있음.',
         f'> 내보내기 당시 승점 {info.get("rtpvp_score")} · 순위 {info.get("rank")}. 11-24 뒤 바뀐 룬(강화·판매·12-04 즐겨찾기 교체)은 반영 안 됨 — '
         '장착 전 게임에서 룬이 그대로인지 확인.', '',
         '## 요약', '', '| 몬스터(옥절 출전 판수) | 속도 | 효저 | 체력 | 치확 | 효적 | 교체 칸 |', '|---|---|---|---|---|---|---|']
    for nm, n, c, s, swaps, note in out:
        if c is None:
            L.append(f'| {nm} ({n}) | - | - | - | - | - | {note} |')
            continue
        f = lambda k: f"{c[k]}→**{s[k]}**" if s[k] != c[k] else str(c[k])
        L.append(f"| {nm} ({n}) | {f('spd')} | {f('res')} | {f('hp')} | {f('cr')} | {f('acc')} | "
                 f"{', '.join(str(o['slot_no']) for o, _ in swaps) or '없음'} |")
    L += ['', '## 교체 내역', '']
    for nm, n, c, s, swaps, note in out:
        if not swaps:
            continue
        L.append(f'### {nm} — 속도 {c["spd"]} → {s["spd"]}')
        for o, r in swaps:
            L.append(f'- 빼기: {rune_text(o)}')
            L.append(f'  - 끼기: {rune_text(r)} · +{r["upgrade_curr"]} · 위치 {where(r)} · id {r["rune_id"]}')
        L.append('')
    dest = os.path.join(ROOT, 'docs', 'okjeol', f'rune-plan-{day}{"-relaxed" if RELAXED else ""}.md')
    with open(dest, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(L) + '\n')
    return out, dest


if __name__ == '__main__':
    low_priority()
    top = int(sys.argv[sys.argv.index('--top') + 1]) if '--top' in sys.argv else 12
    RELAXED = '--relaxed' in sys.argv
    res, dest = main(sys.argv[1], top)
    for nm, n, c, s, swaps, note in res:
        print(nm, n, (c or {}).get('spd'), '->', (s or {}).get('spd'), len(swaps or []), note)
    print(dest)
