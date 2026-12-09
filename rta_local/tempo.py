"""Enemy control kits read from the Korean skill text (design 25 §15.3; 2026-11-26).

User (via the other session): "물드가 광역기 써서 우리팀이 다 빙결이걸렸잖아 … 우리 턴이 잘 안오게된건데 이것도
적스킬과 우리상태를 판단해서라도 파워밸런스가 구현되어야" and "적들이 쿨타임을밀거나 행동불능 방어력약화를거는
몬스터도 사실 파워밸런스에 반영해줘야하거든".

For every active skill of a monster: what it does to OUR team, as the expected loss in 'ally turns':
  gauge   attack gauge N% absorbed / decreased  -> N/100 x chance x hits(per-hit wording)
  cc      freeze / stun / sleep                  -> chance x 1 turn
  cd_up   our skill cooldowns increased          -> 0.5 x chance
  defbrk  defense break                          -> 0.3 x chance (not tempo, but it opens us to burst)
AoE as is, single target x 0.25 (one of our four). Coefficients: power-weights.json 'tempo.*'.
"""
from functools import lru_cache
import json
from pathlib import Path
import re

from rta_local.weights import w

ROOT = Path(__file__).resolve().parents[1]

GAUGE = re.compile(r'공격 ?게이지[를을]?\s*(\d+)%\s*(?:씩\s*)?(흡수|감소)')
CC = re.compile(r'(빙결|기절|수면)')
CD_UP = re.compile(r'(?:재사용 ?시간|쿨타임)[을를이]?\s*(?:\d+\s*턴\s*)?(?:씩\s*)?증가')
DEF_BREAK = re.compile(r'방어력을\s*약화|방어력 약화')
CHANCE = re.compile(r'(\d+)%\s*확률')
CC_KEY = {'빙결': 'freeze', '기절': 'stun', '수면': 'sleep'}
KIND_KO = {'gauge_absorb': '게이지 흡수', 'gauge_down': '게이지 감소', 'freeze': '빙결', 'stun': '기절',
           'sleep': '수면', 'cd_up': '쿨타임 증가', 'defense_break': '방깎'}


@lru_cache(maxsize=1)
def _kb():
    try:
        return json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8')).get('monsters', {})
    except (OSError, ValueError):
        return {}


def _chance(text, pos):
    """Chance written before the effect in the same sentence ('40% 확률로 … 흡수'); none = certain."""
    start = max(text.rfind('.', 0, pos), text.rfind('다.', 0, pos)) + 1
    found = list(CHANCE.finditer(text, start, pos))
    if not found:
        return 1.0
    # '40% 확률로 회복을 방해하고 게이지를 10%씩 흡수': the chance belongs to the first effect only.
    if re.search(r'(?:하고|시키고|주고|걸고),?\s', text[found[-1].end():pos]):
        return 1.0
    return int(found[-1].group(1)) / 100.0


def parse(skill):
    """Effects of one skill on our team: {'kinds': [...], 'loss': float, 'statuses': set}."""
    t = skill.get('text_ko') or ''
    if skill.get('passive') or not t:
        return None
    # Effects that target us, not self / allies: skip sentences about '아군' / '자신의' gauge.
    hits = skill.get('hits') or 1
    per_hit = hits if hits > 1 and ('매 타' in t or '각각' in t) else 1
    kinds, statuses, loss = [], set(), 0.0
    for m in GAUGE.finditer(t):
        before = t[max(0, m.start() - 12):m.start()]
        if '자신' in before or '아군' in before:
            continue
        p = _chance(t, m.start())
        loss += int(m.group(1)) / 100.0 * p * per_hit * w('tempo.gauge', 1.0)
        kinds.append('gauge_absorb' if m.group(2) == '흡수' else 'gauge_down')
    for m in CC.finditer(t):
        before = t[max(0, m.start() - 15):m.start()]
        if '아군' in before or '면역' in t[m.end():m.end() + 6] or '해제' in t[m.end():m.end() + 6]:
            continue
        key = CC_KEY[m.group(1)]
        if key in statuses:
            continue
        loss += min(1.0, _chance(t, m.start()) * per_hit) * w('tempo.cc', 1.0)
        kinds.append(key)
        statuses.add(key)
    m = CD_UP.search(t)
    if m and '적' in t[:m.start()]:
        loss += _chance(t, m.start()) * w('tempo.cd_up', 0.5)
        kinds.append('cd_up')
    m = DEF_BREAK.search(t)
    if m:
        loss += min(1.0, _chance(t, m.start()) * per_hit) * w('tempo.defense_break', 0.3)
        kinds.append('defense_break')
        statuses.add('defense_break')
    if not kinds:
        return None
    if not skill.get('aoe'):
        loss *= w('tempo.single_target', 0.25)
    return {'slot': skill['slot'], 'name_ko': skill.get('name_ko'), 'aoe': bool(skill.get('aoe')),
            'kinds': list(dict.fromkeys(kinds)), 'statuses': statuses, 'loss': round(min(loss, 1.5), 3)}


@lru_cache(maxsize=4096)
def tempo_skills(cid):
    m = _kb().get(str(cid)) or {}
    out = []
    for s in m.get('skills', []):
        p = parse(s)
        if p:
            out.append(p)
    return tuple(out)


def label(cid, entry):
    name = (_kb().get(str(cid)) or {}).get('name_ko') or str(cid)
    kinds = ' '.join(('광역 ' if entry['aoe'] and k in ('freeze', 'stun', 'sleep') else '') + KIND_KO[k]
                     for k in entry['kinds'])
    return '%s %s %s 준비' % (name, entry.get('name_ko') or ('%d번' % entry['slot']), kinds)


def norm(name):
    return str(name).lower().replace(' ', '').replace('_', '').replace('-', '')


def applied_bonus(cid, ally_statuses):
    """Threat bonus for an enemy whose kit applies the control statuses our team has now
    (user: '그 상태를 건 적' — attribution by kit; a banner-confirmed caster gets the same)."""
    if not cid or not ally_statuses:
        return 0.0
    have = {norm(k): n for k, n in ally_statuses.items()}
    kit = set()
    for e in tempo_skills(cid):
        kit |= {norm(s) for s in e['statuses']}
    n = sum(v for k, v in have.items() if k in kit)
    return round(min(w('tempo.applied_cap', 9.0), n * w('tempo.applied_per_ally', 3.0)), 2)
