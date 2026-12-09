"""World Arena builds of one account from a SWEX export (read-only, idle priority).

2026-11-24 user: "이게 옥절 룬 데이터야 확인해서 세팅해요" (SWEX file on the Desktop,
'Summoners War Exporter Files/옥절-<wizard id>.json'). The export holds a login session key,
so it is never copied into the project: only the build summary below is written.

World Arena has its own equipment (world_arena_rune_equip_list / world_arena_artifact_equip_list,
rune -> unit id). For every World Arena favorite this computes the total stats from the unit's
base stats + World Arena runes (main, prefix, substats incl. grind, set bonuses) + artifact main
stat, and lists sets, artifact substats and runes free to move (in no World Arena unit).

Usage: python -X utf8 tools/okjeol_builds.py <export.json> [account2]
Writes data-runtime/<account>-wa-builds.json and docs/okjeol/builds-<date>.md.
"""
import collections
import datetime
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

STAT = {1: ('hp', 0), 2: ('hp', 1), 3: ('atk', 0), 4: ('atk', 1), 5: ('def', 0), 6: ('def', 1),
        8: ('spd', 0), 9: ('cr', 0), 10: ('cd', 0), 11: ('res', 0), 12: ('acc', 0)}
STAT_KO = {1: '체+', 2: '체%', 3: '공+', 4: '공%', 5: '방+', 6: '방%', 8: '속', 9: '치확', 10: '치피', 11: '효저', 12: '효적'}
# set id: (name, pieces, stat, value) — stat sets only add numbers; the others are named.
SETS = {1: ('활력', 2, 'hp%', 15), 2: ('수호', 2, 'def%', 15), 3: ('신속', 4, 'spd%', 25), 4: ('칼날', 2, 'cr', 12),
        5: ('격노', 4, 'cd', 40), 6: ('집중', 2, 'acc', 20), 7: ('인내', 2, 'res', 20), 8: ('맹공', 4, 'atk%', 35),
        10: ('절망', 4, None, 0), 11: ('흡혈', 4, None, 0), 13: ('폭주', 4, None, 0), 14: ('응보', 2, None, 0),
        15: ('의지', 2, None, 0), 16: ('보호', 2, None, 0), 17: ('반격', 2, None, 0), 18: ('파괴', 2, None, 0),
        19: ('투지', 2, None, 0), 20: ('결의', 2, None, 0), 21: ('고양', 2, None, 0), 22: ('명중', 2, None, 0),
        23: ('근성', 2, None, 0), 24: ('봉인', 2, None, 0), 25: ('무형', 1, None, 0), 99: ('태고', 2, None, 0)}
ART_MAIN = {100: 'hp', 101: 'atk', 102: 'def'}


def low_priority():
    try:
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x40)
    except Exception:
        pass


def rune_text(r):
    subs = ' '.join(f"{STAT_KO.get(t, t)}{v + g}" for t, v, _, g in r['sec_eff'])
    pre = f" [{STAT_KO.get(r['prefix_eff'][0])}{r['prefix_eff'][1]}]" if r['prefix_eff'][0] else ''
    return f"{r['slot_no']}번 {SETS.get(r['set_id'], (r['set_id'],))[0]} 주{STAT_KO.get(r['pri_eff'][0])}{pre} | {subs}"


def totals(unit, runes, arts):
    base = {'hp': unit['con'] * 15, 'atk': unit['atk'], 'def': unit['def'], 'spd': unit['spd'],
            'cr': unit['critical_rate'], 'cd': unit['critical_damage'], 'res': unit['resist'], 'acc': unit['accuracy']}
    flat = collections.Counter()
    pct = collections.Counter()

    def add(t, v):
        if t in STAT:
            key, is_pct = STAT[t]
            (pct if is_pct else flat)[key] += v

    for r in runes:
        add(*r['pri_eff'])
        add(*r['prefix_eff'])
        for t, v, _, g in r['sec_eff']:
            add(t, v + g)
    sets = collections.Counter(r['set_id'] for r in runes)
    names = []
    for sid, n in sets.items():
        name, need, stat, value = SETS.get(sid, (str(sid), 2, None, 0))
        k = n // need
        if k:
            names += [name] * k
            if stat:
                key = stat.rstrip('%')
                (pct if stat.endswith('%') else flat)[key] += value * k
    for a in arts:
        t, v = a['pri_effect'][0], a['pri_effect'][1]
        if t in ART_MAIN:
            flat[ART_MAIN[t]] += v
    out = {}
    for key, b in base.items():
        if key in ('hp', 'atk', 'def', 'spd'):
            out[key] = round(b + b * pct[key] / 100 + flat[key])
        else:
            out[key] = b + flat[key]
    return out, names


def main(path, account='account2'):
    import analyze_world_arena as A
    nm = A.names()
    name = lambda m: (nm.get(str(m)) or {}).get('name', str(m))
    d = json.load(open(path, encoding='utf-8'))
    units = {u['unit_id']: u for u in d['unit_list']}
    runes = {r['rune_id']: r for r in d['runes']}
    arts = {a['rid']: a for a in d['artifacts']}
    for u in d['unit_list']:
        runes.update({r['rune_id']: r for r in u['runes']})
        arts.update({a['rid']: a for a in u['artifacts']})
    wa_runes = collections.defaultdict(list)
    for e in d['world_arena_rune_equip_list']:
        if e['rune_id'] in runes:
            wa_runes[e['occupied_id']].append(runes[e['rune_id']])
    wa_arts = collections.defaultdict(list)
    for e in d['world_arena_artifact_equip_list']:
        if e['artifact_id'] in arts:
            wa_arts[e['occupied_id']].append(arts[e['artifact_id']])
    # The selectable World Arena monsters are the profile favorites (monster ids); a monster
    # owned more than once is the copy carrying World Arena runes.
    profile = json.load(open(os.path.join(ROOT, 'profiles', f'rta-local-{account}.json'), encoding='utf-8'))
    copies = collections.defaultdict(list)
    for u in d['unit_list']:
        copies[str(u['unit_master_id'])].append(u)
    rows = []
    for master in profile['favorites']:
        if not copies.get(master):
            continue
        u = max(copies[master], key=lambda c: (len(wa_runes.get(c['unit_id'], [])), c['class'], c['unit_level']))
        uid = u['unit_id']
        rs = sorted(wa_runes.get(uid, []), key=lambda r: r['slot_no'])
        art = wa_arts.get(uid, [])
        stats, sets = totals(u, rs, art)
        rows.append({'unit_id': uid, 'master': u['unit_master_id'], 'name': name(u['unit_master_id']),
                     'level': u['unit_level'], 'stars': u['class'], 'stats': stats, 'sets': sets,
                     'rune_count': len(rs), 'runes': [rune_text(r) for r in rs],
                     'rune_ids': [r['rune_id'] for r in rs],
                     'mains': {r['slot_no']: STAT_KO.get(r['pri_eff'][0]) for r in rs if r['slot_no'] in (2, 4, 6)},
                     'artifacts': [{'slot': a['slot'], 'main': a['pri_effect'][0],
                                    'subs': [[s[0], s[1]] for s in a['sec_effects']]} for a in art],
                     'relics': [{'type': r['type'], 'pri': r['pri_effect'], 'sec': r['sec_effect']} for r in u.get('relics') or []],
                     'skills': u['skills']})
    used = {e['rune_id'] for e in d['world_arena_rune_equip_list']}
    free = [r for rid, r in runes.items() if rid not in used and r['class'] >= 6 and r['upgrade_curr'] >= 12]
    info = d.get('rtpvp_info') or {}
    out = {'generated': datetime.datetime.now().isoformat(timespec='seconds'), 'account': account,
           'export_time': d.get('tvalue'), 'score': info.get('rtpvp_score'), 'rank': info.get('rank'),
           'record': [info.get('win_count'), info.get('lose_count'), info.get('draw_count')],
           'units': rows, 'free_runes_6star_12plus': len(free), 'runes_total': len(runes),
           'wa_runes_equipped': len(used)}
    os.makedirs(os.path.join(ROOT, 'data-runtime'), exist_ok=True)
    with open(os.path.join(ROOT, 'data-runtime', f'{account}-wa-builds.json'), 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    day = datetime.date.today().isoformat()
    lines = [f'# {account} 월드아레나 빌드 {day} (SWEX 내보내기 기준)', '',
             f"- 승점 {out['score']} · 순위 {out['rank']} · 시즌 전적 {out['record'][0]}승 {out['record'][1]}패",
             f"- 월드아레나 전용 장착 룬 {out['wa_runes_equipped']}개, 전체 룬 {out['runes_total']}개, "
             f"월드아레나 미사용 6성 +12 이상 룬 {out['free_runes_6star_12plus']}개", '',
             '| 몬스터 | 룬 | 세트 | 2/4/6 주옵 | 체력 | 공격 | 방어 | 속도 | 치확 | 치피 | 효저 | 효적 |',
             '|---|---|---|---|---|---|---|---|---|---|---|---|']
    for r in sorted(rows, key=lambda r: -r['stats']['spd']):
        s = r['stats']
        lines.append(f"| {r['name']} | {r['rune_count']} | {'+'.join(r['sets']) or '-'} | "
                     f"{'/'.join(str(r['mains'].get(k, '-')) for k in (2, 4, 6))} | {s['hp']} | {s['atk']} | {s['def']} | "
                     f"{s['spd']} | {s['cr']} | {s['cd']} | {s['res']} | {s['acc']} |")
    with open(os.path.join(ROOT, 'docs', 'okjeol', f'builds-{day}.md'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    return out


if __name__ == '__main__':
    low_priority()
    o = main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else 'account2')
    print(len(o['units']), 'units', o['score'], o['rank'])
