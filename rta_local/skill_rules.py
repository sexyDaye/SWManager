"""Skill-vs-target rules from the Korean skill text (design 25 §12; data-reference/skill-rules.json).

2026-11-25 user: "풍라클은 적이 면역일때 2번,3번 스킬 쓰면안되잖아? 그런것들도 분류를 잘 해요".
`wasted(cid, slot, target)` is True when using our monster `cid`'s skill `slot` on `target` is pointless:
  - bomb skills / bomb detonators / pure debuff-control skills on an immune target (unless the skill
    removes buffs first or ignores immunity),
  - a detonator on a target that has no bomb of ours (tracked per match by the caller, optional),
  - damage-core skills on an invincible/defended target (same as the old cooldown-attack rule).
`value_factor(...)` < 1 for skills that still work but lose their rider (attack + debuff vs immunity).
"""
from functools import lru_cache
import json
from pathlib import Path


@lru_cache(maxsize=1)
def rules():
    path = Path(__file__).resolve().parents[1] / 'data-reference/skill-rules.json'
    try:
        return json.loads(path.read_text(encoding='utf8')).get('monsters', {})
    except (OSError, ValueError):
        return {}


def _names(values):
    return {str(v).lower().replace(' ', '').replace('_', '') for v in values or ()}


def states(target):
    names = _names(getattr(target, 'buffs', ()))
    out = set()
    if getattr(target, 'immunity', False) or 'immunity' in names:
        out.add('immunity')
    if names & {'invincible', 'invincibility'}:
        out.add('invincible')
    if 'defend' in names:
        out.add('defend')
    return out


def rule(cid, slot):
    return ((rules().get(str(cid)) or {}).get('skills') or {}).get(str(slot))


def wasted(cid, slot, target, bombs=None):
    r = rule(cid, slot)
    if not r:
        return False
    st = states(target)
    if st & set(r.get('blocked') or ()):
        return True
    if 'bomb_on_target' in (r.get('requires') or ()) and bombs is not None:
        return getattr(target, 'id', None) not in bombs
    return False


def value_factor(cid, slot, target):
    r = rule(cid, slot)
    if not r:
        return 1.0
    return 0.6 if states(target) & set(r.get('reduced') or ()) else 1.0
