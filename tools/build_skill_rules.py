"""Build data-reference/skill-rules.json: when a skill is wasted on a target (design 25 §12, S1).

2026-11-25 user: "풍라클은 적이 면역일때 2번,3번 스킬 쓰면안되잖아? 그런것들도 분류를 잘 해요".
Rules are read from the in-game Korean skill text (skill-kb.json text_ko, max level) + roles:

  core      what the skill is for: damage / bomb / debuff / control / strip / heal / buff / revive
  blocked   target states that make the skill pointless:
              immunity   bomb skills (세아라·기아나 2번 '폭탄'), bomb detonators ('폭탄을 즉시 폭발': no bomb can
                         sit on an immune target), and pure debuff/control skills without real damage —
                         unless the skill removes buffs first ('강화 효과를 … 제거하고 …') or ignores immunity
              invincible / defend   damage-core skills without a strip (kept from the old rule)
  reduced   target states that only lower the value (attack + debuff rider vs immunity)
  counters  states the skill removes (strip: invincible, defend, immunity, soul protection, endure, shield)
  requires  'bomb_on_target' for detonators
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DEBUFF_WORDS = ('지속피해', '기절', '빙결', '수면', '도발', '침묵', '망각', '방어력을 약화', '방어력을 감소',
                '공격력을 약화', '공격력을 감소', '공격속도', '느리게', '회복 방해', '회복불가', '표식', '빗맞음',
                '쿨타임이 증가', '재사용 시간이 증가', '봉인', '속박', '약화 효과를 겁니다', '약화효과를 겁니다')
CONTROL_WORDS = ('기절', '빙결', '수면', '도발', '침묵', '망각')
STRIP = re.compile(r'강화\s?효과를\s?(모두\s?|\d+개\s?|하나\s?)?제거')
IGNORE_IMMUNITY = re.compile(r'면역(을|\s?효과를|\s?효과)?\s?무시|면역에\s?관계없이|면역 상태(인|의) 적에게도')
BOMB = re.compile(r'폭탄')
DETONATE = re.compile(r'폭탄(을|이)?\s?(즉시\s?)?(폭발|터뜨)')
STRIPPABLE = ['invincible', 'defend', 'immunity', 'soul_protection', 'endure', 'shield']


def classify(s):
    text = s.get('text_ko') or ''
    roles = set(s.get('roles') or [])
    mult = s.get('multiplier') or 0.0
    strip = bool(STRIP.search(text)) or 'strip' in roles
    strip_pos = STRIP.search(text).start() if STRIP.search(text) else None
    debuffs = [w for w in DEBUFF_WORDS if w in text]
    first_debuff = min((text.find(w) for w in debuffs), default=None)
    strip_first = strip and (first_debuff is None or (strip_pos is not None and strip_pos < first_debuff))
    ignores = bool(IGNORE_IMMUNITY.search(text))
    bomb = bool(BOMB.search(text))
    detonate = bool(DETONATE.search(text))
    damage = mult >= 2.5 or ('attack' in roles and mult > 0)
    if s.get('passive'):
        core = 'passive'
    elif bomb:
        core = 'bomb'
    elif strip and not damage:
        core = 'strip'
    elif damage:
        core = 'damage'
    elif debuffs and any(w in text for w in CONTROL_WORDS):
        core = 'control'
    elif debuffs:
        core = 'debuff'
    elif roles & {'heal', 'self_heal', 'regeneration', 'hp_balance'}:
        core = 'heal'
    elif 'revive' in roles:
        core = 'revive'
    else:
        core = 'buff' if roles & {'shield', 'immunity', 'invincible', 'attack_bar', 'buff', 'defend'} else 'other'
    blocked, reduced, requires = [], [], []
    target_enemy = core in ('bomb', 'damage', 'control', 'debuff', 'strip')
    if target_enemy and not ignores and not strip_first:
        if core in ('bomb', 'control', 'debuff') or detonate:
            blocked.append('immunity')
        elif debuffs or bomb:
            reduced.append('immunity')
    if detonate:
        requires.append('bomb_on_target')
    if core in ('damage', 'bomb') and not strip:
        blocked += ['invincible', 'defend']
    return {'core': core, 'blocked': blocked, 'reduced': reduced, 'requires': requires,
            'counters': STRIPPABLE if strip else [], 'strip_first': strip_first, 'ignores_immunity': ignores,
            'debuffs': debuffs}


def build():
    kb = json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8'))['monsters']
    out = {}
    for cid, m in kb.items():
        rows = {}
        for s in m.get('skills', []):
            if not s.get('text_ko'):
                continue
            rows[str(s['slot'])] = dict(classify(s), name_ko=s.get('name_ko'))
        if rows:
            out[cid] = {'name': m.get('name'), 'name_ko': m.get('name_ko'), 'skills': rows}
    return out


if __name__ == '__main__':
    data = build()
    dst = ROOT / 'data-reference/skill-rules.json'
    dst.write_text(json.dumps({'schema': 1, 'monsters': data}, ensure_ascii=False, indent=0), encoding='utf-8')
    imm = sum(1 for m in data.values() for s in m['skills'].values() if 'immunity' in s['blocked'])
    bomb = sum(1 for m in data.values() for s in m['skills'].values() if s['core'] == 'bomb')
    print(dst, len(data), 'blocked by immunity', imm, 'bomb skills', bomb)
