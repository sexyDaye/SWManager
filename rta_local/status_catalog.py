"""Every buff / debuff the game shows, what it means and what the engine does about it
(design 25 §14; 2026-11-25 user: "모든 버프와 디버프에 대한 이해가 필요할거같아요 … 피해반사나 다른것들도 많으니까 학습 잘해요").

Keys are the engine's status names (also used in UnitState.buffs/debuffs). `icon` = the swarfarm icon
(data-reference/status-icons-swarfarm/<icon>.png, downloaded with the user's OK 2026-11-25) used as a
recognition template when no in-game template exists.

Effects on decisions (applied by rta_local/threat.py and policy):
  threat     add to that enemy's threat (positive = more dangerous now)
  ehp        multiply effective HP for the kill decision (shield > 1, brand < 1 …)
  avoid      hitting it hurts us / is wasted (reflect, counter, invincible …) -> prefer another target
             unless the skill strips; 'strip_first' marks states a strip skill should remove first
  no_kill    cannot be killed now (endure) / comes back (soul protection)
  disabled   the enemy cannot act on its next turn
"""

STATUS = {
    # ---- buffs (on enemies: bad for us) ----
    'attack_up':       {'ko': '공격력 강화', 'kind': 'buff', 'icon': 'buff_attack_up', 'threat': 6},
    'defense_up':      {'ko': '방어력 강화', 'kind': 'buff', 'icon': 'buff_defence_up', 'ehp': 1.6},
    'crit_up':         {'ko': '치명타 확률 강화', 'kind': 'buff', 'icon': 'buff_crit_up', 'threat': 4},
    'crit_resist_up':  {'ko': '치명 저항 강화', 'kind': 'buff', 'icon': 'buff_crit_down', 'ehp': 1.15},
    'speed_up':        {'ko': '공격속도 증가', 'kind': 'buff', 'icon': 'buff_speed', 'threat': 3},
    'recovery':        {'ko': '지속 회복', 'kind': 'buff', 'icon': 'buff_heal', 'ehp': 1.15, 'strip_first': True},
    'counter':         {'ko': '반격', 'kind': 'buff', 'icon': 'buff_counter', 'avoid': 'counter', 'threat': 2},
    'immunity':        {'ko': '면역', 'kind': 'buff', 'icon': 'buff_immune', 'blocks': ['debuff']},
    'invincible':      {'ko': '무적', 'kind': 'buff', 'icon': 'buff_invinciblity', 'avoid': 'no_damage', 'strip_first': True},
    'reflect':         {'ko': '피해 반사', 'kind': 'buff', 'icon': 'buff_reflect', 'avoid': 'reflect', 'strip_first': True},
    'shield':          {'ko': '보호막', 'kind': 'buff', 'icon': 'buff_shield', 'ehp': 1.25},
    'endure':          {'ko': '버티기', 'kind': 'buff', 'icon': 'buff_endure', 'no_kill': 'endure', 'strip_first': True},
    'defend':          {'ko': '방어(보호)', 'kind': 'buff', 'icon': 'buff_protect', 'avoid': 'no_damage'},
    'soul_protection': {'ko': '영혼 보호', 'kind': 'buff', 'icon': 'buff_soul_protect', 'no_kill': 'revives', 'strip_first': True},
    'threat':          {'ko': '위협', 'kind': 'buff', 'icon': 'buff_threat', 'forces_target': True},
    'knowledge':       {'ko': '지식', 'kind': 'buff', 'icon': 'buff_knowledge', 'threat': 2},
    'mana_fury':       {'ko': '마나 폭주', 'kind': 'buff', 'icon': 'buff_manafury', 'threat': 4},
    'vampire':         {'ko': '흡혈', 'kind': 'buff', 'icon': 'buff_vampire', 'ehp': 1.1},
    'berserk':         {'ko': '광폭화', 'kind': 'buff', 'icon': 'buff_berserk', 'threat': 6},
    'soul_stone':      {'ko': '영혼석', 'kind': 'buff', 'icon': 'buff_soul_stone'},
    'magic_reflect':   {'ko': '마법 반사', 'kind': 'buff', 'icon': 'buff_magic_reflect', 'avoid': 'reflect'},
    'stealth':         {'ko': '은신', 'kind': 'buff', 'icon': 'buff_stealth', 'avoid': 'untargetable'},
    # ---- debuffs (on enemies: good for us) ----
    'glancing':        {'ko': '빗맞음 증가', 'kind': 'debuff', 'icon': 'debuff_glancing_hit', 'threat': -3},
    'attack_break':    {'ko': '공격력 약화', 'kind': 'debuff', 'icon': 'debuff_attack_down', 'threat': -5},
    'defense_break':   {'ko': '방어력 약화', 'kind': 'debuff', 'icon': 'debuff_defence_down', 'ehp': 0.5},
    'slow':            {'ko': '공격속도 감소', 'kind': 'debuff', 'icon': 'debuff_slow', 'threat': -3},
    'block_buffs':     {'ko': '강화 효과 불가', 'kind': 'debuff', 'icon': 'debuff_block_buffs'},
    'bomb':            {'ko': '폭탄', 'kind': 'debuff', 'icon': 'debuff_bomb', 'ehp': 0.85},
    'provoke':         {'ko': '도발', 'kind': 'debuff', 'icon': 'debuff_provoke', 'threat': -6},
    'sleep':           {'ko': '수면', 'kind': 'debuff', 'icon': 'debuff_sleep', 'disabled': True},
    'dot':             {'ko': '지속 피해', 'kind': 'debuff', 'icon': 'debuff_dot', 'ehp': 0.9},
    'freeze':          {'ko': '빙결', 'kind': 'debuff', 'icon': 'debuff_freeze', 'disabled': True},
    'stun':            {'ko': '기절', 'kind': 'debuff', 'icon': 'debuff_stun', 'disabled': True},
    'unrecoverable':   {'ko': '회복 불가', 'kind': 'debuff', 'icon': 'debuff_block_heal', 'ehp': 0.9},
    'silence':         {'ko': '침묵', 'kind': 'debuff', 'icon': 'debuff_silence', 'threat': -8},
    'brand':           {'ko': '표식', 'kind': 'debuff', 'icon': 'debuff_brand', 'ehp': 0.8},
    'oblivion':        {'ko': '망각', 'kind': 'debuff', 'icon': 'debuff_oblivious', 'ehp': 0.9, 'threat': -2},
    'cleanse_block':   {'ko': '해제 불가', 'kind': 'debuff', 'icon': 'debuff_cleanse_block'},
    'suppress':        {'ko': '억제', 'kind': 'debuff', 'icon': 'debuff_suppress', 'threat': -3},
    'death_curse':     {'ko': '죽음의 저주', 'kind': 'debuff', 'icon': 'debuff_deathcurse', 'ehp': 0.9},
    'irresistible':    {'ko': '저항 불가', 'kind': 'debuff', 'icon': 'debuff_irresistible'},
    'seal':            {'ko': '봉인', 'kind': 'debuff', 'icon': 'debuff_seal', 'threat': -3},
    'unrevivable':     {'ko': '부활 불가', 'kind': 'debuff', 'icon': 'debuff_unrevivable'},
    'mark':            {'ko': '표적', 'kind': 'debuff', 'icon': 'debuff_mark', 'ehp': 0.9},
}
ICON_TO_STATUS = {v['icon']: k for k, v in STATUS.items()}


def swarfarm_names():
    """status key -> the skill-catalog effect name ('Immunity', 'Stun' …) via the icon file name."""
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / 'data-reference/swarfarm/snapshots'
    try:
        snap = sorted(root.glob('*/skill-effects.json'))[-1]
        rows = json.loads(snap.read_text(encoding='utf8'))
    except (IndexError, OSError, ValueError):
        return {}
    rows = rows if isinstance(rows, list) else rows.get('results', rows)
    return {ICON_TO_STATUS[r['icon_filename'][:-4]]: r['name'] for r in rows
            if r.get('icon_filename') and r['icon_filename'][:-4] in ICON_TO_STATUS}


def unit_fields(buffs, debuffs):
    """UnitState extras for a unit whose statuses were read: catalog names next to ours (the skill
    planner compares effect names such as 'Shield' / 'Stun'), and its immunity / heal / cleanse flags."""
    sw = swarfarm_names()
    b = sorted(set(buffs) | {sw[k] for k in buffs if k in sw})
    d = sorted(set(debuffs) | {sw[k] for k in debuffs if k in sw})
    return {'buffs': b, 'debuffs': d, 'immunity': 'immunity' in buffs,
            'heal_blocked': 'unrecoverable' in debuffs, 'cleanse_blocked': 'cleanse_block' in debuffs}


def _norm(names):
    return {str(n).lower().replace(' ', '').replace('-', '') for n in names or ()}


def effects(buffs=(), debuffs=(), turns=None):
    """Summed decision effects of a unit's visible statuses. `turns` {status: turns left} scales
    threat / ehp effects by the duration weight (design 25 §15: stun 2 turns > stun 1 turn).
    Values come from data-reference/power-weights.json ('status.<key>.threat/ehp'), else STATUS."""
    from rta_local.weights import w
    turns = turns or {}
    names = _norm(buffs) | _norm(debuffs)
    keys = [k for k in STATUS if k.replace('_', '') in {n.replace('_', '') for n in names}]
    out = {'threat': 0.0, 'ehp': 1.0, 'avoid': set(), 'no_kill': set(), 'disabled': False,
           'strip_first': set(), 'forces_target': False, 'keys': keys}
    for k in keys:
        s = STATUS[k]
        dur = w('duration.%d' % min(3, max(1, int(turns.get(k, 1) or 1))), 1.0)
        out['threat'] += w('status.%s.threat' % k, s.get('threat', 0)) * dur
        ehp = w('status.%s.ehp' % k, s.get('ehp', 1.0))
        out['ehp'] *= max(.2, 1 + (ehp - 1) * dur) if ehp < 1 else ehp      # weakening debuffs grow with duration
        if s.get('avoid'):
            out['avoid'].add(s['avoid'])
        if s.get('no_kill'):
            out['no_kill'].add(s['no_kill'])
        if s.get('disabled'):
            out['disabled'] = True
        if s.get('strip_first'):
            out['strip_first'].add(k)
        if s.get('forces_target'):
            out['forces_target'] = True
    return out
