"""Pair the in-game collection capture (Korean skills) with skill-kb.json (design 24, ③⑤).

Input: data-runtime/skill-collect/*.jsonl from tools/okjeol_ui/collect_skills.py.
Identity: element + base stats (HP/ATK/DEF/SPD on the collection page equal swarfarm base_stats);
3 of 4 stats are accepted when OCR dropped one. Slots: the icon column lists leader skill first
(if any) then skills top = last slot … bottom = skill 1.
Max-level values from the Korean text: '(쿨타임 N턴)' minus every 'Lv.x 쿨타임 1턴 감소', summed
'피해량 N%증가' — cross-checked against the English KB (user 2026-11-25 '스킬이 만렙인 기준').
Output: data-reference/skill-kb-ko.json (read by build_skill_kb.py).
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SRC = ROOT / 'data-runtime/skill-collect'
DST = ROOT / 'data-reference/skill-kb-ko.json'


def catalog():
    data = json.loads((ROOT / 'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))['monsters']
    rows = data.values() if isinstance(data, dict) else data
    out = []
    for m in rows:
        b = m.get('base_stats') or {}
        st = (b.get('base_hp'), b.get('base_attack'), b.get('base_defense'), b.get('speed'))
        if all(st) and m.get('com2us_id'):
            out.append((m['element'], st, m))
    return out


def match(rows, element, stats):
    st = tuple(stats[-4:])
    exact = [m for e, s, m in rows if e == element and s == st]
    if exact or len(stats) < 3:
        return exact
    loose = [m for e, s, m in rows if e == element and sum(a == b for a, b in zip(s, st)) >= 3]
    if loose:
        return loose
    tail = tuple(stats[-3:])                               # HP missing: ATK/DEF/SPD
    got = [m for e, s, m in rows if e == element and s[1:] == tail]
    return got or fuzzy(rows, element, stats) or unique_tail(rows, element, stats)


def unique_tail(rows, element, stats):
    """Last resort (그라니트 6240/255/309/99 read as 2/5/309/99): align the read from the end (SPD
    last), need SPD plus one more stat exact, and exactly one awakened monster of the element."""
    if len(stats) < 3:
        return []
    def exact(s):
        pairs = list(zip(reversed(s), reversed(stats)))
        return pairs[0][0] == pairs[0][1], sum(a == b for a, b in pairs)
    best = [(exact(s), s, m) for e, s, m in rows if e == element and (m.get('awaken_level') or 0) >= 1]
    best = [x for x in best if x[0][0] and x[0][1] >= 2]
    top = max((x[0][1] for x in best), default=0)
    hit = [x for x in best if x[0][1] == top]
    return [m for _, _, m in hit] if hit and len({x[1] for x in hit}) == 1 else []


def fuzzy(rows, element, stats):
    """OCR dropped digits (아라곤 12675/62/6/102 = 12675/626/670/102): exact = 2 points, a read
    that is a prefix of the true value = 1. Needs 2+ exact and one unique best (stat twins allowed)."""
    if len(stats) != 4:
        return []
    def score(s):
        exact = sum(a == b for a, b in zip(s, stats))
        part = sum(a != b and str(a).startswith(str(b)) for a, b in zip(s, stats))
        return (exact, exact * 2 + part) if exact + part == 4 else (exact, 0)
    scored = [(score(s), s, m) for e, s, m in rows if e == element]
    scored = [x for x in scored if x[0][0] >= 2 and x[0][1] > 0]
    if not scored:
        return []
    best = max(x[0][1] for x in scored)
    top = [x for x in scored if x[0][1] == best]
    return [m for _, _, m in top] if len({x[1] for x in top}) == 1 else []


def signature_score(kbs, own):
    """How well captured skills fit a KB monster: count, passive slots and max cooldowns."""
    if len(kbs) != len(own):
        return -1
    pts = 0
    for k, s in zip(kbs, own):
        if ('패시브' in s['name']) != bool(k.get('passive')):
            return -1
        cd = max_level(s).get('max_cooldown')
        if cd and k.get('cooldown'):
            if cd != k['cooldown']:
                return -1
            pts += 1
    return pts


def by_signature(rows, kb, row):
    """Stats read too badly to match (예거 626/100 of 12675/670/626/100): candidates of the element
    whose SPD equals the last read number and that contain one more read value; keep the unique one
    whose skill signature (count, passive slots, every readable max cooldown) fits."""
    st = [x for x in (row.get('stats') or []) if x >= 50]
    if len(st) < 2:
        return []
    own = [s for s in row['skills'] if s['name'].replace(' ', '') != '리더스킬'][::-1]
    cands = [m for e, s, m in rows if e == row['element'] and (m.get('awaken_level') or 0) >= 1
             and s[3] == st[-1] and any(x in s[:3] for x in st[:-1])]
    scored = [(signature_score((kb.get(str(m['com2us_id'])) or {}).get('skills', []), own), m) for m in cands]
    scored = [x for x in scored if x[0] >= 1]
    if not scored:
        return []
    best = max(x[0] for x in scored)
    top = [m for sc, m in scored if sc == best]
    stats = {tuple(m['base_stats'].values()) for m in top}
    return top if len(stats) == 1 else []


def preferred(ms):
    """Main game id (5 digits) before collab/variant copies with the same stats."""
    return sorted(ms, key=lambda m: (len(str(m['com2us_id'])) != 5, m['com2us_id']))


def fix_percent(text):
    """Windows OCR reads '%' as '96' after a number ('5096 확률' = '50% 확률', '1096 감소' = '10% 감소')."""
    return re.sub(r'(\d{1,3})96(?=\s*(확률|씩|증가|감소|만큼|의|를|이|에|까지|로|\)|$))', lambda m: m.group(1) + '%', text or '')


def max_level(skill):
    text = skill.get('text', '')
    levels = skill.get('levels') or []
    base = re.search(r'쿨타임\s*(\d+)\s*턴', text)
    cuts = sum(1 for l in levels if re.search(r'쿨타임\s*1\s*턴\s*감소', l))
    dmg = sum(int(n) for l in levels for n in re.findall(r'피해량\s*(\d+)\s*%', l))
    out = {'damage_up': dmg}
    if base:
        out['cooldown'] = int(base.group(1))
        out['max_cooldown'] = max(1, int(base.group(1)) - cuts)
    return out


def merge(paths):
    rows = catalog()
    kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
    out = json.loads(DST.read_text(encoding='utf8')).get('monsters', {}) if DST.exists() else {}
    report = {'matched': 0, 'unmatched': [], 'slot_mismatch': [], 'cooldown_mismatch': []}
    for path in paths:
        for line in Path(path).read_text(encoding='utf8').splitlines():
            row = json.loads(line)
            ms = [m for m in preferred(match(rows, row['element'], row.get('stats') or []))
                  if not m['name'].startswith('Homunculus')]          # player-built skills: not collected
            if not ms:
                ms = by_signature(rows, kb, row)
            if not ms:
                report['unmatched'].append((row['element'], row['name_ko'], row.get('stats')))
                continue
            skills = row['skills']
            leader = next((s for s in skills if s['name'].replace(' ', '') == '리더스킬'), None)
            own = [s for s in skills if s is not leader][::-1]
            # Same base stats = collab twins (RYU/Douglas, Ezio/Patrick: same skills) or the two forms
            # of a form monster (Helena, Masha: different skills). Keep candidates whose skill count fits.
            fit = [m for m in ms if len((kb.get(str(m['com2us_id'])) or {}).get('skills', [])) in (len(own), 2 * len(own))]
            ms = fit or ms
            if row.get('form') and len(ms) > 1:
                # Two forms of one monster: the form whose passive slots and max cooldowns fit best.
                def score(m):
                    kbs = (kb.get(str(m['com2us_id'])) or {}).get('skills', [])
                    pts = 0
                    for i, s in enumerate(own):
                        k = kbs[i] if i < len(kbs) else {}
                        pts += ('패시브' in s['name']) == bool(k.get('passive'))
                        cd = max_level(s).get('max_cooldown')
                        pts += bool(cd and cd == k.get('cooldown'))
                    return pts
                best = max(score(m) for m in ms)
                tied = sorted((m for m in ms if score(m) == best), key=lambda m: m['com2us_id'])
                # Same signature (헬레나 유니콘/인간): the collection opens on the base form = lower id.
                ms = [tied[min(row['form'], len(tied)) - 1]] if len(tied) == 2 else tied
            # Collab twins (same stats, different English names: Yennefer / Tarnisha) share skills,
            # but the Korean name belongs to one of them (rta_local.ko_names, 2026-11-25).
            sound_owner = None
            if len({m['name'] for m in ms}) > 1 and row.get('name_ko'):
                from rta_local.ko_names import best_by_sound
                sound_owner = best_by_sound(row['name_ko'], [(str(m['com2us_id']), m['name']) for m in ms])
            for m in ms:
                cid = str(m['com2us_id'])
                kbs = (kb.get(cid) or {}).get('skills', [])
                slots = [k['slot'] for k in kbs]
                dual = len(kbs) == 2 * len(own) and len(set(slots)) == len(own)
                # Dual units (카르엘과 라노아): the KB lists both characters' skills under the same
                # slot numbers; form 1 = first occurrence of each slot, form 2 = second.
                occ = (row.get('form') or 1) - 1 if dual else 0
                if dual:
                    kbs = [k for i, k in enumerate(kbs) if slots[:i].count(k['slot']) == occ]
                if len(kbs) != len(own):
                    report['slot_mismatch'].append((cid, m['name'], row['name_ko'], len(kbs), len(own)))
                old = out.get(cid) if dual else None
                name_ko = row['name_ko']
                if sound_owner and cid != sound_owner:
                    # The twin's own row sets its name; keep a name it already has, never this one.
                    name_ko = (out.get(cid) or {}).get('name_ko') if (out.get(cid) or {}).get('name_owner') else None
                entry = {'name': m['name'], 'name_ko': name_ko, 'element': row['element'],
                         'name_owner': bool(sound_owner == cid) or bool((out.get(cid) or {}).get('name_owner')),
                         'leader_ko': fix_percent(leader['text']) if leader else None,
                         'skills': [x for x in (old or {}).get('skills', []) if x.get('occ', 0) != occ]}
                for i, s in enumerate(own):
                    lv = max_level(s)
                    k = kbs[i] if i < len(kbs) else {}
                    entry['skills'].append({'slot': k.get('slot', i + 1), 'occ': occ, 'name_ko': s['name'],
                                            'text_ko': fix_percent(s['text']), 'levels_ko': s.get('levels') or [], **lv})
                    if lv.get('max_cooldown') and k.get('cooldown') and lv['max_cooldown'] != k['cooldown']:
                        report['cooldown_mismatch'].append((cid, m['name'], i + 1, k['cooldown'], lv['max_cooldown']))
                out[cid] = entry
            report['matched'] += 1
    DST.write_text(json.dumps({'schema': 1, 'monsters': out}, ensure_ascii=False, indent=0), encoding='utf-8')
    return out, report


if __name__ == '__main__':
    paths = sys.argv[1:] or sorted(p for p in SRC.glob('*.jsonl') if not p.name.startswith('test'))
    out, rep = merge(paths)
    print(DST, len(out), 'matched rows', rep['matched'])
    for key in ('unmatched', 'slot_mismatch', 'cooldown_mismatch'):
        print(key, len(rep[key]))
        for r in rep[key][:15]:
            print('  ', r)
