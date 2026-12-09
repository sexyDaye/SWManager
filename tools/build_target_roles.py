"""Build data-reference/target-roles.json: kill-priority roles for every monster.

2026-11-25 user: "어떤 몬스터가 딜러인지 그리고 딜러가 아니더라도 어떤몬스터 먼저 잡아야하는지 분류할것 …
부활하는몬스터들에 대해서도 무슨몬스터가있는지 어떻게할지 계산해요".

Sources (offline): swarfarm catalog skills (roles, effects, multiplier formulas) through
SkillPlanner, and data-reference/target-traits.json (revive, self_revive, fatal_survival, …).

Roles (a monster can have several):
  reviver      revives allies (skill role 'revive' / trait revive)
  dealer       Attack archetype, or a single-target/AOE damage skill >= DEALER_COEF ATK-equivalent,
               or speed-scaling / ignore-defense damage
  healer       heals allies (team 'heal' / 'regeneration' / 'hp_balance')
  protector    gives allies invincible / shield / defend / soul protection / immunity / damage reduce
  controller   stun / freeze / sleep / provoke style control on enemies
  stripper     removes enemy buffs
  booster      raises allies' attack bar or reduces cooldowns
Survival flags (hard to finish): self_revive, fatal_survival (survives a lethal hit),
  passive_damage_reduction, damage_reflect, single_hit_damage_cap, self_sustain.

Kill-priority weight = max over roles of ROLE_WEIGHT (+ small extras for a second role).
Classes: S >= 34, A >= 26, B >= 18, C otherwise.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ROLE_WEIGHT = {'reviver': 40, 'dealer': 32, 'healer': 26, 'protector': 24, 'controller': 20,
               'stripper': 16, 'booster': 16}
DEALER_COEF = 5.5          # ATK-equivalent multiplier of the strongest damage skill
CLASSES = ((34, 'S'), (26, 'A'), (18, 'B'), (0, 'C'))


def coef(formula):
    """ATK-equivalent coefficient of a swarfarm multiplier formula (rough)."""
    if not formula:
        return 0.0
    total = 0.0
    for num, var in re.findall(r'([0-9.]+)\s*\*\s*\{(\w+)\}', formula):
        try:
            n = float(num)
        except ValueError:
            continue
        total += n * {'ATK': 1.0, 'DEF': .75, 'SPD': .1}.get(var, 0)
    return total


def build():
    from swmanager.skill_catalog import SkillPlanner
    planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
    traits = json.loads((ROOT / 'data-reference/target-traits.json').read_text('utf8'))['monsters']
    out = {}
    for mid, m in planner.monsters.items():
        skills = [planner.skills.get(str(s)) for s in m.get('skill_ids') or []]
        skills = [s for s in skills if s]
        t = (traits.get(mid) or {}).get('traits', {})
        roles = set()
        best = 0.0
        for s in skills:
            r = set(s.get('roles') or [])
            effects = s.get('effects') or []
            ally = s.get('target') in ('ally', 'allies') or any(not e.get('self') and e.get('role') in
                                                                   ('heal', 'shield', 'invincible', 'defend', 'soul_protection', 'immunity', 'revive', 'attack_bar', 'damage_reduce') for e in effects)
            if s.get('damage') and s.get('target') == 'enemy' and not s.get('passive'):
                best = max(best, coef(s.get('multiplier_formula')))
            if 'revive' in r:
                roles.add('reviver')
            if r & {'heal', 'regeneration', 'hp_balance'} and ally:
                roles.add('healer')
            if r & {'invincible', 'shield', 'defend', 'soul_protection', 'immunity', 'damage_reduce'} and ally:
                roles.add('protector')
            if 'control' in r and s.get('target') == 'enemy':
                roles.add('controller')
            if 'strip' in r and s.get('target') == 'enemy':
                roles.add('stripper')
            if r & {'attack_bar', 'cooldown_reduce'} and ally:
                roles.add('booster')
        if t.get('revive'):
            roles.add('reviver')
        if (m.get('archetype') == 'Attack' or best >= DEALER_COEF or t.get('speed_scaling_damage')
                or t.get('ignore_defense')):
            roles.add('dealer')
        weights = sorted((ROLE_WEIGHT[r] for r in roles), reverse=True)
        weight = (weights[0] + (3 if len(weights) > 1 else 0) + (2 if len(weights) > 2 else 0)) if weights else 12
        cls = next(c for floor, c in CLASSES if weight >= floor)
        survival = sorted(k for k in ('self_revive', 'fatal_survival', 'passive_damage_reduction', 'damage_reflect',
                                      'single_hit_damage_cap', 'self_sustain') if t.get(k))
        out[str(m.get('com2us_id') or mid)] = {
            'name': m.get('name'), 'element': m.get('element'), 'archetype': m.get('archetype'),
            'roles': sorted(roles, key=lambda r: -ROLE_WEIGHT[r]), 'damage_coef': round(best, 2),
            'weight': weight, 'class': cls, 'survival': survival}
    return out


if __name__ == '__main__':
    data = build()
    # Danger (2026-11-25 user: "어떤몬스터가 가장 위험한지 판단해서 우선타겟팅"): role weight
    # + how much our account2 pool loses when it is fielded (Punisher 2+3 matchups, pick-rate free)
    # + its own bracket win rate. Points are kill-priority weight units.
    from rta_local.meta_stats import account_stats
    import json as _json
    st = account_stats('account2')
    pool = _json.loads((ROOT / 'profiles/rta-local-account2.json').read_text('utf8'))['favorites']
    for mid, row in data.items():
        threat = sum(-st.vs(o, mid) for o in pool) / len(pool) if pool else 0.0
        base = st.base(mid)
        row['threat'] = round(100 * threat, 2)
        row['danger'] = round(row['weight'] + max(-6, min(12, 250 * threat + 150 * base)), 1)
    dst = ROOT / 'data-reference/target-roles.json'
    dst.write_text(json.dumps({'schema': 1, 'role_weight': ROLE_WEIGHT, 'dealer_coef': DEALER_COEF,
                               'monsters': data}, ensure_ascii=False, indent=0), encoding='utf-8')
    print(dst, len(data))
