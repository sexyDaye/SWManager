"""Build data-reference/skill-kb.json: what every monster can do in battle (design 24, stage 4).

2026-11-25 user: "애초에 우리는 몬스터들 스킬을 미리 다 알고있고 상대방이 몬스터 픽하면 아 이몬스터면 이스킬쓰는데..
처럼 알고있는 형태여야 해요 … 지식베이스 보강작업 바로해요".

Per monster (com2us id): skills with full skill-up cooldown (RTA = max skill-ups), hits, AOE,
ATK-equivalent multiplier, roles and a per-skill danger; mechanics read from skill text:
  low_hp_burst   stronger when its own HP is low / ignores DEF below a threshold (Dragon Knight family)
  form           form-changing monster (transforms_to, riding/dismount, form keywords) + how it changes
  revive_ally / self_revive / soul_protection / endure / invincible / fatal_survival
Sources: swarfarm snapshot skills.json (cooltime, hits, level progress) + catalog monsters.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from build_target_roles import coef  # noqa: E402

SNAP = sorted((ROOT / 'data-reference/swarfarm/snapshots').glob('*/skills.json'))[-1]
FORM_WORDS = re.compile(r'\b(transform|form\b|forms\b|riding|ride|dismount|mount|human form|beast form|druid form)', re.I)
LOW_HP = re.compile(r'(as your HP (drops|decreases)|lower your HP|HP is below (\d+)%|HP is (\d+)% or (lower|below))', re.I)


# Typical values (ATK = 1) to turn any swarfarm formula into an ATK-equivalent multiplier.
FORMULA_VALUES = {'ATK': 1.0, 'MAX HP': 23.0, 'DEF': .75, 'SPD': 280.0, 'Target MAX HP': 23.0,
                  'Target Current HP %': .5, 'Current HP %': .5, "Attacker's Level": 40.0, 'Relative SPD': 1.2,
                  'Alive Enemies': 4.0, 'Target SPD': 250.0, 'Current HP': 11.5, 'Missing HP': 11.5,
                  'Living Ally %': 1.0, 'Surviving Allies': 4.0, 'Life Share': 23.0, 'Life Share (AOE)': 23.0,
                  'Alive Allies %': 1.0}


def evaluate(formula):
    """ATK-equivalent of a swarfarm formula string; unknown terms count 0, result clamped 0..30."""
    if not formula:
        return 0.0
    def run(values):
        expr = re.sub(r'\{([^}]+)\}', lambda m: '(%r)' % values(m.group(1)), formula).replace('%', '/100')
        if not re.fullmatch(r'[0-9.+\-*/() ]+', expr):
            return None
        try:
            return float(eval(expr, {'__builtins__': {}}, {}))
        except Exception:
            return None
    value = run(lambda k: FORMULA_VALUES.get(k, 0.0))
    flat = run(lambda k: 0.0) or 0.0          # flat additions (e.g. '+ 180') are not a multiplier
    if value is None:
        return 0.0
    return max(0.0, min(30.0, value - flat))


SKILL_UP = {'Damage': 'damage', 'Effect Rate': 'effect_rate', 'Recovery': 'recovery', 'Shield': 'shield',
            'Attack Bar Recovery': 'attack_bar'}
COOLDOWN_KINDS = (
    ('reset', re.compile(r'reset\w* (the )?(cool ?time|cooldown)|(cool ?time|cooldown)s? .{0,40}(is|are) reset', re.I)),
    ('enemy_increase', re.compile(r"increas\w* (the )?(enemy'?s? )?(skill )?(cool ?time|cooldown)|(cool ?time|cooldown)( time)? by \d turn", re.I)),
    ('reduce', re.compile(r'(reduc|decreas)\w* (the )?(skill )?(cool ?time|cooldown)|(cool ?time|cooldown) .{0,30}(reduced|decreased)', re.I)),
    ('extra_turn', re.compile(r'(gains?|get|grants?) (an )?(additional|extra|another) turn|another turn', re.I)))


KO_COOLDOWN = (
    ('reset', re.compile(r'(재사용 ?시간|쿨타임).{0,12}초기화')),
    ('enemy_increase', re.compile(r'적.{0,30}(재사용 ?시간|쿨타임).{0,12}증가')),
    ('reduce', re.compile(r'(재사용 ?시간|쿨타임)[을를이가]? ?\d* ?턴? ?(감소|줄)')),
    ('extra_turn', re.compile(r'추가 ?턴|턴을 ?한 ?번 ?더|한 번 더 (행동|턴)')))
KO_PATH = ROOT / 'data-reference/skill-kb-ko.json'
# What a damage formula scales on (design 25 dealer profile: HP-scaling dealers are dealers too).
SCALE_TOKENS = {'ATK': 'atk', 'MAX HP': 'hp', 'DEF': 'def', 'SPD': 'spd', 'Relative SPD': 'spd',
                'Target MAX HP': 'target_hp', 'Target Current HP %': 'target_hp_pct', 'Missing HP': 'missing_hp',
                'Current HP %': 'own_hp_pct', 'Current HP': 'own_hp'}


def korean():
    """In-game collection capture paired by tools/merge_skill_ko.py (Korean names/text, max-level cd)."""
    try:
        return json.loads(KO_PATH.read_text('utf8')).get('monsters', {})
    except (OSError, ValueError):
        return {}


def skill_up(skill):
    """Totals of every skill-up (RTA = max skill level, user 2026-11-25 '스킬이 만렙인 기준')."""
    out = {}
    for line in skill.get('level_progress_description') or []:
        m = re.match(r'\s*([A-Za-z ]+?) \+(\d+)%', line.strip())
        if m and m.group(1) in SKILL_UP:
            key = SKILL_UP[m.group(1)]
            out[key] = out.get(key, 0) + int(m.group(2))
    return out


def full_cooldown(skill):
    base = skill.get('cooltime')
    if not base:
        return None
    cuts = sum(1 for p in skill.get('level_progress_description') or [] if 'Cooltime Turn -1' in p)
    return max(1, base - cuts)


def skill_danger(s, roles, cd):
    """Points for how much a ready skill threatens us (design 24 stage 5)."""
    d = 0.0
    if s.get('multiplier'):
        d += min(30, 3 * s['multiplier']) * (1.4 if s.get('aoe') else 1.0)
    d += 12 * ('revive' in roles) + 8 * ('strip' in roles) + 8 * ('control' in roles) + 6 * ('ignore_defense' in roles)
    d += 5 * bool(roles & {'invincible', 'soul_protection', 'shield', 'immunity'}) + 5 * ('heal' in roles)
    if cd and cd >= 4:
        d *= 1.2                     # long cooldown skills are the big plays
    return round(d, 1)


def build():
    raw = json.loads(SNAP.read_text('utf8'))
    rows = raw if isinstance(raw, list) else raw.get('results', raw)
    rows = list(rows.values()) if isinstance(rows, dict) else rows
    by_id = {r['id']: r for r in rows}
    from swmanager.skill_catalog import SkillPlanner
    planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
    out = {}
    ko_all = korean()
    for mid, m in planner.monsters.items():
        skills = []
        mech = {}
        text_all = ''
        for sid in m.get('skill_ids') or []:
            cs = planner.skills.get(str(sid)) or {}
            sw = by_id.get(int(sid)) or {}
            text = (sw.get('description') or cs.get('description') or '')
            text_all += ' ' + text
            roles = set(cs.get('roles') or [])
            if re.search(r'ignor\w* (the )?(enemy\'?s? )?defense', text, re.I):
                roles.add('ignore_defense')
            cd = full_cooldown(sw)
            up = skill_up(sw)
            row = {'slot': cs.get('slot') or sw.get('slot'), 'name': cs.get('name') or sw.get('name'),
                   'base_cooldown': sw.get('cooltime'), 'skill_up': up,
                   'cooldown_effects': [k for k, rx in COOLDOWN_KINDS if rx.search(text)],
                   'cooldown': cd, 'hits': sw.get('hits'), 'aoe': bool(cs.get('aoe') or sw.get('aoe')),
                   'passive': bool(cs.get('passive') or sw.get('passive')),
                   'multiplier': round(evaluate(sw.get('multiplier_formula')) or coef(cs.get('multiplier_formula')), 2)
                                 if cs.get('damage') or 'attack' in roles else 0.0,
                   'roles': sorted(roles)}
            formula = sw.get('multiplier_formula') or ''
            row['scale'] = sorted({SCALE_TOKENS[t] for t in re.findall(r'\{([^}]+)\}', formula) if t in SCALE_TOKENS})
            row['base_multiplier'] = row['multiplier']
            row['multiplier'] = round(row['multiplier'] * (1 + up.get('damage', 0) / 100), 2)   # max skill level
            row['danger'] = 0.0 if row['passive'] else skill_danger(row, roles, cd)
            if 'reset' in row['cooldown_effects'] or 'extra_turn' in row['cooldown_effects']:
                row['danger'] = round(row['danger'] + 6, 1)       # big skills come back sooner (쿨초·추가 턴)
            if LOW_HP.search(text) and not row['passive']:
                row['danger'] = round(row['danger'] + 10, 1)      # stronger as its own HP drops (design 24)
            skills.append(row)
            low = LOW_HP.search(text)
            if low and cs.get('damage'):
                th = next((int(g) for g in low.groups() if g and g.isdigit()), None)
                mech['low_hp_burst'] = {'slot': row['slot'], 'threshold': (th or 30) / 100,
                                        'ignore_defense': 'ignore_defense' in roles}
            for role in ('revive', 'soul_protection', 'endure', 'invincible'):
                if role in roles:
                    mech.setdefault(role, []).append(row['slot'])
        ko = ko_all.get(str(m.get('com2us_id') or mid))
        if ko:
            for i, row in enumerate(skills):
                occ = [r['slot'] for r in skills[:i]].count(row['slot'])     # dual units repeat slots
                k = next((x for x in ko['skills'] if x['slot'] == row['slot'] and x.get('occ', 0) == occ), None)
                if not k:
                    continue
                row.update(name_ko=k['name_ko'], text_ko=k['text_ko'], levels_ko=k['levels_ko'])
                extra = [kind for kind, rx in KO_COOLDOWN if rx.search(k['text_ko'])]
                row['cooldown_effects'] = sorted(set(row['cooldown_effects']) | set(extra))
                if k.get('max_cooldown') and k['max_cooldown'] != row['cooldown']:
                    row['cooldown_ko'] = k['max_cooldown']      # in-game text wins on disagreement
        if m.get('transforms_to') or FORM_WORDS.search(text_all):
            mech['form'] = {'transforms_to': m.get('transforms_to'),
                            'text': next((s.strip() for s in re.split(r'(?<=\.)\s', text_all) if FORM_WORDS.search(s)), '')[:200]}
        out[str(m.get('com2us_id') or mid)] = {'name': m.get('name'), 'element': m.get('element'),
                                                'name_ko': (ko or {}).get('name_ko'),
                                                'leader_ko': (ko or {}).get('leader_ko'),
                                                'skills': skills, 'mechanics': mech}
    return out


if __name__ == '__main__':
    data = build()
    dst = ROOT / 'data-reference/skill-kb.json'
    dst.write_text(json.dumps({'schema': 1, 'source': str(SNAP.relative_to(ROOT)), 'monsters': data},
                              ensure_ascii=False, indent=0), encoding='utf-8')
    forms = sum(1 for v in data.values() if 'form' in v['mechanics'])
    low = sum(1 for v in data.values() if 'low_hp_burst' in v['mechanics'])
    print(dst, len(data), 'forms', forms, 'low_hp_burst', low)
