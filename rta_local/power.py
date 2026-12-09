"""Power balance v2 + learning features (design 25 §15; 2026-11-25).

User: "적팀의 디버프와 버프들이 수천개의 케이스 … 파워밸런스 점수를 계산" -> no case table: each status has an
effect value (status_catalog / power-weights.json) and the side scores compose them:

  theirs = scale x sum_enemies  hp x ehp(statuses, turns, minus what our strips can remove) x threat
  ours   = 100 x mean_allies( hp x ehp x offense(attack up / crit up / attack break …) x availability )
           x usable-kit share (§12: immunity/invincible leave skills without a target)
  interactions: if our team owns a strip skill, enemy statuses it counters (invincible, immunity,
  shield, endure, soul protection, reflect …) only count (1 - strip_relief); if it owns a cleanse,
  our own debuffs only count (1 - cleanse_relief).
`features()` flattens a snapshot for tools/fit_power_weights.py (weights learned from match results).
"""
from functools import lru_cache
import json
from pathlib import Path

from rta_local.status_catalog import STATUS, effects
from rta_local.weights import w

ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def _kb():
    try:
        return json.loads((ROOT / 'data-reference/skill-kb.json').read_text(encoding='utf8')).get('monsters', {})
    except (OSError, ValueError):
        return {}


def team_has(team, kind):
    """kind 'strip' (removes enemy buffs) or 'cleanse' (removes our debuffs) in any active skill of the team."""
    from rta_local.skill_rules import rules
    r = rules()
    for cid in team or ():
        if kind == 'strip':
            for rule in ((r.get(str(cid)) or {}).get('skills') or {}).values():
                if rule.get('core') == 'strip' or rule.get('counters'):
                    return True
        if kind == 'cleanse':
            for s in (_kb().get(str(cid)) or {}).get('skills', []):
                if not s.get('passive') and 'cleanse' in (s.get('roles') or []):
                    return True
    return False


def _ehp(buffs, debuffs, turns, partly=(), relief=0.0):
    full = effects([b for b in buffs if b not in partly], [d for d in debuffs if d not in partly], turns)['ehp']
    if not partly:
        return full
    pf = effects([b for b in buffs if b in partly], [d for d in debuffs if d in partly], turns)['ehp']
    return full * (1 + (pf - 1) * (1 - relief))


def offense(buffs, debuffs):
    mult = 1.0
    for k in set(buffs or ()) | set(debuffs or ()):
        mult *= w('power.offense.%s' % k, 1.0)
    return mult


DISABLING = ('stun', 'freeze', 'sleep')


def availability_of(debuffs, turns=None):
    """Share of a unit's action we keep. §15.3 (2026-11-26): a longer freeze / stun / sleep loses more
    (1 turn 0.3, 2 turns 0.09, 3+ turns 0.05 with the duration weights 1 / 1.3 / 1.5)."""
    d = set(debuffs or ())
    if d & set(DISABLING):
        t = max(int((turns or {}).get(k, 1) or 1) for k in DISABLING if k in d)
        dur = w('duration.%d' % min(3, max(1, t)), 1.0)
        return round(max(w('power.disabled_floor', 0.05), 1 - (1 - w('power.disabled', 0.3)) * dur), 3)
    if d & {'silence', 'provoke'}:
        return w('power.silenced_or_provoked', 0.6)
    return 1.0


COUNTERABLE = {k for k, v in STATUS.items() if v['kind'] == 'buff'
               and (v.get('strip_first') or v.get('avoid') or v.get('no_kill') or v.get('ehp', 1) > 1)} | {'immunity'}


def tempo_risk(enemies):
    """§15.3: expected loss of our turns from the enemies' ready control skills (gauge absorb /
    decrease, AoE freeze / stun / sleep, cooldown increase, defense break), readiness from the threat
    engine's cooldown state (enemy row 'ready' {slot: R}; unseen = ready). Returns (total, causes)."""
    from rta_local.tempo import label, tempo_skills
    total, causes = 0.0, []
    for e in enemies or ():
        if not e.get('cid') or (e.get('hp') or 0) <= 0:
            continue
        ready = e.get('ready') or {}
        disabled = bool(set(e.get('debuffs') or ()) & set(DISABLING))
        best = None
        for s in tempo_skills(e['cid']):
            r = ready.get(str(s['slot']), ready.get(s['slot'], 1.0))
            r = r if isinstance(r, (int, float)) else 1.0
            v = s['loss'] * r * (w('power.disabled', 0.3) if disabled else 1.0)
            if best is None or v > best[0]:
                best = (v, s, r)
        if best and best[0] > 0:
            total += best[0]
            if best[0] >= w('tempo.cause_min', 0.15) and best[2] >= .9:
                causes.append((best[0], label(e['cid'], best[1])))
    return round(total, 3), [c for _, c in sorted(causes, key=lambda x: -x[0])]


def ally_status_causes(allies):
    """Our visible control statuses as overlay causes ('아군 빙결 3', '아군 방깎 2')."""
    ko = {'freeze': '빙결', 'stun': '기절', 'sleep': '수면', 'defense_break': '방깎'}
    counts = {}
    for a in allies or ():
        for k in set(a.get('debuffs') or ()) & set(ko):
            counts[k] = counts.get(k, 0) + 1
    return ['아군 %s %d' % (ko[k], n) for k, n in sorted(counts.items(), key=lambda x: -x[1])
            if n >= (2 if k == 'defense_break' else 1)]


def side_scores(allies, enemies, team, kit):
    strip = team_has(team, 'strip')
    cleanse = team_has(team, 'cleanse')
    theirs = 0.0
    for e in enemies:
        hp = e.get('hp') or 0
        if hp <= 0:
            continue
        buffs, debuffs, turns = e.get('buffs') or (), e.get('debuffs') or (), e.get('status_turns') or {}
        partly = {b for b in buffs if b in COUNTERABLE} if strip else set()
        theirs += hp * _ehp(buffs, debuffs, turns, partly, w('power.strip_relief', 0.5)) * (e.get('threat') or 0)
    theirs *= w('power.theirs_scale', 0.5)
    vals = []
    for a in allies:
        hp = a.get('hp')
        if not isinstance(hp, (int, float)):
            continue
        buffs, debuffs, turns = a.get('buffs') or (), a.get('debuffs') or (), a.get('status_turns') or {}
        partly = set(debuffs) if cleanse else set()
        eh = _ehp(buffs, debuffs, turns, partly, w('power.cleanse_relief', 0.5))
        able = availability_of(debuffs, turns)
        if cleanse and able < 1:
            able = able + (1 - able) * w('power.cleanse_relief', 0.5)
        vals.append(hp * min(2.0, eh) * offense(buffs, debuffs) * able)
    kit_share = sum(kit.values()) / len(kit) if kit else 1.0
    ours = 100 * (sum(vals) / len(vals) if vals else 0.0) * kit_share
    tempo, enemy_causes = tempo_risk(enemies)
    tempo_pen = min(w('power.tempo_cap', 0.5), w('power.tempo_k', 0.4) * tempo)
    ours *= 1 - tempo_pen
    causes = ally_status_causes(allies) + enemy_causes
    return {'ours': round(ours, 1), 'theirs': round(theirs, 1), 'balance': round(ours - theirs, 1),
            'strip_ready': strip, 'cleanse_ready': cleanse, 'kit_share': round(kit_share, 2),
            'tempo': tempo, 'tempo_penalty': round(tempo_pen, 3), 'causes': causes[:3]}


def features(snapshot):
    """Flat numeric features of one match-log snapshot (learning input; names are stable).
    Monster data columns (dealer tier counts now; usage builds / 2-4-6 verdicts as they arrive)
    are added here so the learner sees them without other changes."""
    f = {}
    al = [a for a in snapshot.get('allies', []) if isinstance(a.get('hp'), (int, float))]
    en = [e for e in snapshot.get('enemies', []) if isinstance(e.get('hp'), (int, float))]
    f['ally_hp_sum'] = round(sum(a['hp'] for a in al), 3)
    f['enemy_hp_sum'] = round(sum(e['hp'] for e in en), 3)
    f['ally_alive'] = sum(1 for a in al if a['hp'] > 0)
    f['enemy_alive'] = sum(1 for e in en if e['hp'] > 0)
    for side, units in (('ally', al), ('enemy', en)):
        for u in units:
            for k in list(u.get('buffs') or ()) + list(u.get('debuffs') or ()):
                if k in STATUS:
                    t = (u.get('status_turns') or {}).get(k, 1)
                    f['%s_%s' % (side, k)] = f.get('%s_%s' % (side, k), 0) + t
    for tier in ('D1', 'D2', 'D3'):
        f['enemy_%s_alive' % tier] = sum(1 for e in en if e.get('tier') == tier and e['hp'] > 0)
    f['enemy_threat_sum'] = round(sum((e.get('threat') or 0) * e['hp'] for e in en), 2)
    try:
        builds = json.loads((ROOT / 'data-reference/usage-builds.json').read_text(encoding='utf8')).get('monsters', {})
    except (OSError, ValueError):
        builds = {}
    f['enemy_usage_dealers_alive'] = sum(1 for e in en if e['hp'] > 0 and (builds.get(str(e.get('cid'))) or {}).get('build')
                                         in ('dealer', 'hp_dealer', 'def_dealer'))
    pw = snapshot.get('power') or {}
    for k in ('ours', 'theirs', 'balance', 'kit_share'):
        if isinstance(pw.get(k), (int, float)):
            f['power_' + k] = pw[k]
    f['enemy_tempo_ready'] = pw.get('tempo') if isinstance(pw.get('tempo'), (int, float)) else 0.0
    f['ally_disabled_turns'] = sum(max(int((a.get('status_turns') or {}).get(k, 1) or 1) for k in DISABLING
                                       if k in (a.get('debuffs') or ())) for a in al
                                   if set(a.get('debuffs') or ()) & set(DISABLING))
    f['strip_ready'] = int(bool(pw.get('strip_ready')))
    f['cleanse_ready'] = int(bool(pw.get('cleanse_ready')))
    f['turn'] = snapshot.get('turn') or 0
    return f
