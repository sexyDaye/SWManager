"""Live enemy threat for World Arena (design 25 §4, T1; 2026-11-25).

User: "딜러포지션의 몬스터는 최우선순위로 잡도록 위험도를 높게 … 그 딜러의 메인스킬이 빠지면 위험도가
낮아졌다가 … 쿨타임이 턴마다 돌거아니야? 그럼 위험도는 점점더 점진적으로 증가 … 0.1초 단위로 위험도를 새롭게 평가".

threat(e) = base(e)                      dealer tier / role danger (dealer-profile.json, target-roles.json)
          + sum_s w(s) * R_s             skill danger x readiness (main damage skill x1.5)
          + imminent(e)                  about to act (attack bar / speed order) — optional input
          + context(e)                   attack/crit buffs, our low-HP units, DK burst, second form
          - disabled(e)                  stunned/frozen/asleep: its ready skills do not threaten now
Readiness R: unobserved = 1 (worst case). Seen used -> cd_left = max-level cooldown, R = r0 (0.15;
0.35 for reset / extra-turn kits). Each turn that enemy takes: cd_left - 1 and
R = r0 + (1 - r0) * (1 - cd_left / cd) ** GAMMA  -> rises slowly, then steeply right before ready.
Everything is pure arithmetic on a small state: recomputed on every frame (<= 50 ms).

Design 26 (2026-11-25, only when weights kill_priority.enabled): base = default kill priority
(data-reference/kill-priority.json: tier + dealer kit + damage rune build + utility + mechanics),
readiness floor P_round (violent / extra turns can tick a cooldown twice before our next action),
skill part x (1 + p_extra x second) x (1 + tempo), kill-chain bonus, unidentified enemy = draft average.
"""
from dataclasses import dataclass, field
from functools import lru_cache
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
from rta_local.weights import w   # design 25 §15.2: every coefficient comes from power-weights.json

R0 = w('threat.r0', 0.15)
R0_FAST = w('threat.r0_fast', 0.35)
GAMMA = w('threat.gamma', 1.5)
MAIN_WEIGHT = w('threat.main_weight', 1.5)
NEUTRAL_BASE = w('threat.neutral_base', 20.0)
DISABLE_NAMES = {'stun', 'freeze', 'sleep'}
POWER_BUFFS = {'attackup', 'attack_up', 'critup', 'crit_up', 'critical_rate_up'}

# 2026-11-28 (user: "실레나 오늘자로그 검수해서 개선"): in 16 옥절 losses of 11-28 the enemy that actually did the
# most damage started at threat rank 3-4 (support-built 간달프 / 안젤라 / 레골라스 …) and was never hit in 11.
# The live publisher (swmanager/wa_threat_live.py) now splits our HP loss of each interval among the enemies seen
# using a skill in it; uid -> {'dealt', 'total'} lives here so policy.danger() and the overlay see it.
# uids are 'account:match:enemy:N' (unique per match). Bounded: oldest entries dropped past OBSERVED_MAX.
OBSERVED = {}
OBSERVED_MAX = 400


def note_observed(match_key, dealt, total):
    """Replace the observed damage of one match: dealt = {uid: our HP lost to it}, total = attributed loss."""
    for uid in [u for u in OBSERVED if OBSERVED[u].get('match') == match_key]:
        OBSERVED.pop(uid, None)
    for uid, v in dealt.items():
        OBSERVED[uid] = {'match': match_key, 'dealt': float(v), 'total': float(total)}
    while len(OBSERVED) > OBSERVED_MAX:
        OBSERVED.pop(next(iter(OBSERVED)))


def observed_bonus(uid):
    """Threat bonus from damage seen this match: k x (share - even 1/4), capped, ramped in by how much loss is
    attributed (full at 0.6 = 60% of one ally's HP). Replay of 27 옥절 matches of 11-28: the enemy that did the most
    damage was the top threat in 12% of loss turns before, 21% with k 80 / cap 30 / ramp 0.6 (wins 29% -> 41%);
    k 30 / cap 15 gave only 15% (the real killers sat 20-36 below the top)."""
    o = OBSERVED.get(str(uid)) if uid is not None else None
    if not o or o['total'] < w('threat.observed_min_total', 0.3):
        return 0.0
    share = o['dealt'] / o['total']
    raw = min(w('threat.observed_cap', 30.0), max(0.0, w('threat.observed_k', 80.0) * (share - 0.25)))
    return round(raw * min(1.0, o['total'] / w('threat.observed_ramp', 0.6)), 2)



def _load(name):
    try:
        return json.loads((ROOT / 'data-reference' / name).read_text(encoding='utf8')).get('monsters', {})
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=1)
def knowledge():
    return _load('skill-kb.json'), _load('dealer-profile.json'), _load('target-roles.json')


@lru_cache(maxsize=1)
def kill_priority():
    """Design 26 default kill priority per monster (tools/build_kill_priority.py)."""
    return _load('kill-priority.json')


def kp_enabled():
    return bool(w('kill_priority.enabled', False))


def _kp_danger(cid):
    e = kill_priority().get(str(cid))
    if not e:
        return None
    return w('kill_priority.danger_lo', 15.0) + w('kill_priority.danger_span', 0.35) * e['base']


def _norm(names):
    return {str(n).lower().replace(' ', '').replace('-', '') for n in names or ()}


def base_danger(cid):
    """Dealer tier danger (D1 40 / D2 32 / D3 24) or role danger; the larger. Unknown = neutral."""
    if cid is None:
        return NEUTRAL_BASE
    if kp_enabled():                                # design 26: tier + kit + rune build + utility + mechanics
        d = _kp_danger(cid)
        if d is not None:
            return round(d, 2)
    kb, dealers, roles = knowledge()
    tier = (dealers.get(str(cid)) or {}).get('tier')
    d = w('dealer_danger.%s' % tier, 0) if tier in ('D1', 'D2', 'D3') else 0
    r = roles.get(str(cid)) or {}
    role = r.get('danger', r.get('weight', 0)) or 0
    return float(max(d, role) or NEUTRAL_BASE)


HEAL_PUNISH = re.compile(r'적이 (체력을 )?회복할 때마다')


@lru_cache(maxsize=4096)
def heal_punisher(cid):
    """Kit text punishes the enemy's healing (gauge per heal, DEF-ignoring hit after N heals; Lexy type)."""
    try:
        kb, _, _ = knowledge()
        return any(HEAL_PUNISH.search(s.get('text_ko') or '') for s in (kb.get(str(cid)) or {}).get('skills', []))
    except Exception:
        return False


def active_skills(cid):
    kb, dealers, _ = knowledge()
    m = kb.get(str(cid)) or {}
    main = ((dealers.get(str(cid)) or {}).get('main_skill') or {}).get('slot')
    out = []
    for s in m.get('skills', []):
        if s.get('passive'):
            continue
        fast = bool({'reset', 'extra_turn'} & set(s.get('cooldown_effects') or []))
        out.append({'slot': s['slot'], 'cooldown': s.get('cooldown') or 0, 'danger': s.get('danger') or 0.0,
                    'main': s['slot'] == main, 'fast': fast})
    # 2026-12-06 (옥절 18:21, user: "왜 두마리보다 불 쌍둥이천사가 위험밸류가 더 높아요?"): two-form monsters
    # (카르엘과 라노아 등 쌍둥이천사 5종, KB lists 나팔 and 활 forms on the same slots) had all 6 skills summed as if both
    # forms acted at once. Only one form is out at a time -> per slot keep the most dangerous one (worst case).
    by_slot = {}
    for sk in out:
        cur = by_slot.get(sk['slot'])
        if cur is None or sk['danger'] > cur['danger']:
            by_slot[sk['slot']] = sk
    return list(by_slot.values()) if len(by_slot) < len(out) else out


@dataclass
class EnemyState:
    uid: str
    cid: str = None
    cd_left: dict = field(default_factory=dict)     # slot -> turns until ready (absent = never seen used)
    turns: int = 0

    def used(self, slot):
        """Seen using `slot` (stage 3 recognition): that skill goes on its full max-level cooldown."""
        sk = next((s for s in active_skills(self.cid) if s['slot'] == slot), None)
        if sk and sk['cooldown']:
            self.cd_left[slot] = sk['cooldown']

    # Design 26 §4: extra turns (violent rune / extra-turn skills) inside one round.
    turns_seen: int = 0          # enemy turns observed this match
    extra_seen: int = 0          # of them, turns taken again before our next action (violent / skill extra turn)

    def took_turn(self, reduce=0, extra=False):
        """The enemy acted (or got a cooldown reduction): every tracked cooldown ticks down.
        extra=True: this turn came right after its own previous turn with no action of ours in between."""
        self.turns += 1
        self.turns_seen += 1
        self.extra_seen += 1 if extra else 0
        self.cd_left = {k: max(0, v - 1 - reduce) for k, v in self.cd_left.items()}

    def p_prior(self):
        """Extra-turn chance per action before observation: violent share x proc, plus extra-turn skills."""
        e = kill_priority().get(str(self.cid)) or {}
        p_v = e.get('p_violent', 0.0) or 0.0
        p_s = 0.0
        for x in e.get('extra_turn_skills', ()):
            sk = next((s for s in active_skills(self.cid) if s['slot'] == x['slot']), None)
            r = self.readiness(sk) if sk else 1.0          # a passive extra-turn effect is always on
            p_s = max(p_s, x['p'] * (1.0 if r >= 1 else 0.0))
        return 1 - (1 - p_v) * (1 - p_s)

    def p_x(self):
        """Posterior extra-turn chance in this match (observed consecutive actions raise it)."""
        n0 = w('violent.prior_n', 4)
        prior = self.p_prior()
        p = (prior * n0 + self.extra_seen) / (n0 + self.turns_seen)
        # Observation only raises it (design 26 §4): a few normal turns are weak evidence against a
        # 22% violent proc, and threat must keep rising while a cooldown ticks (user rule).
        return min(w('violent.p_cap', 0.6), max(prior, p))

    def round_ready(self, skill):
        """P(the skill can be used before our next action). cd_left <= 1: its next action;
        cd_left = c: needs c-1 extra turns first (violent can tick the cooldown twice in one round)."""
        if skill['slot'] not in self.cd_left or not skill['cooldown']:
            return 1.0
        c = self.cd_left[skill['slot']]
        if c <= 1:
            return 1.0
        p = self.p_x()
        if w('violent.chain', True):
            return round(p ** (c - 1), 4)
        return round(p, 4) if c == 2 else 0.0

    def effective(self, skill):
        return max(self.readiness(skill), self.round_ready(skill))

    def readiness(self, skill):
        if skill['slot'] not in self.cd_left or not skill['cooldown']:
            return 1.0
        left = self.cd_left[skill['slot']]
        r0 = R0_FAST if skill['fast'] else R0
        return round(r0 + (1 - r0) * (1 - left / skill['cooldown']) ** GAMMA, 4)


def threat(state, hp=1.0, buffs=(), debuffs=(), imminent=0.0, our_low_hp=0, second_form=False, turns=None,
           draft_cids=None, ally_statuses=None):
    """Current threat of one enemy (higher = kill sooner). Pure function of the inputs.
    draft_cids: the opponent's drafted monsters (design 26 §5-8: an unidentified enemy gets their average)."""
    kp = kp_enabled()
    seen = observed_bonus(state.uid)
    if state.cid is None:
        known = [c for c in (draft_cids or ()) if c is not None]
        if kp and known:
            return round(sum(base_danger(c) for c in known) / len(known) + seen, 2)
        return round(base_danger(None) + seen, 2)
    base = base_danger(state.cid)
    skills = active_skills(state.cid)
    ready_of = state.effective if kp else state.readiness
    ready = sum(s['danger'] * (MAIN_WEIGHT if s['main'] else 1.0) * ready_of(s) for s in skills)
    # Normalise the skill part so a fully loaded kit adds ~ +20 for a big dealer.
    ready = ready / w('threat.skill_norm', 4.0)
    entry = (kill_priority().get(str(state.cid)) or {}) if kp else {}
    if kp:
        # Design 26 §4: an extra turn (violent / skill) is a second attack in the same round.
        ready *= 1 + state.p_x() * w('violent.second', 0.5)
        # 2026-11-26: a support-built monster (Vanessa: HP runes) does not hit as its multipliers say;
        # scale the skill part by how much it is a real dealer (kit or rune build).
        raw = entry.get('raw') or {}
        if raw:
            lo = w('kill_priority.support_skill_factor', 0.5)
            ready *= lo + (1 - lo) * max(raw.get('K', 0.0), raw.get('B', 0.0))
            # Damage that lives in a passive (Zeratu's Forbidden Power) has no skill multiplier in the KB:
            # proven dealers (kit or rune build) get a flat dealer weight on top.
            ready += w('kill_priority.dealer_bonus', 8.0) * max(raw.get('K', 0.0), raw.get('B', 0.0) if raw.get('K', 0.0) else 0.0)
        ready *= 1 + w('kill_priority.tempo_skill', 0.2) * (entry.get('tempo') or 0.0)
    from rta_local.status_catalog import effects
    fx = effects(buffs, debuffs, turns)           # design 25 §14/§15: every visible buff/debuff x turns left
    if fx['disabled']:
        ready *= w('threat.disabled_factor', 0.3)  # stunned / frozen / asleep: its skills wait a turn
    ctx = fx['threat']                            # attack up +6, silence -8, provoke -6 …
    kb, dealers, _ = knowledge()
    tier = (dealers.get(str(state.cid)) or {}).get('tier')
    if our_low_hp and tier in ('D1', 'D2'):
        ctx += w('threat.our_low_hp_bonus', 4.0)
    burst = ((kb.get(str(state.cid)) or {}).get('mechanics') or {}).get('low_hp_burst')
    if burst and hp <= burst.get('threshold', .3):
        ctx += w('threat.low_hp_burst_bonus', 10.0)
    if second_form:
        ctx += w('threat.second_form_bonus', 6.0)
    if heal_punisher(state.cid):
        # 2026-11-27 20:45 옥절 30th (user: "불암살자가 진짜 너무 쎈 딜러인데 원인파악을 못했다고?"): 렉시's passive
        # (every enemy heal +15% gauge, after 5 heals a DEF-ignoring hit) has no multiplier in the KB, so it read
        # 44.7 and one-shot our 랙돌. Our teams heal every round: a heal-punishing kit is a burst dealer.
        ctx += w('threat.heal_punish_bonus', 8.0)
    if ally_statuses:
        # §15.3 (2026-11-26 user: "쿨타임을밀거나 행동불능 방어력약화를거는 몬스터"): our units now carry
        # freeze / stun / sleep / defense break that this enemy's kit applies -> it is the one controlling us.
        from rta_local.tempo import applied_bonus
        ctx += applied_bonus(state.cid, ally_statuses)
    if kp and our_low_hp and entry.get('kill_chain_slots'):
        ctx += w('kill_priority.chain_on_kill', 6.0)   # e.g. Vanessa: a kill chains Seal of Fire
    if kp:
        # Design 27: learned per-monster correction from 옥절's own matches (who actually killed us).
        try:
            from rta_local.match_review import threat_adj
            ctx += threat_adj(state.cid)
        except Exception:
            pass
        ctx += replay_target_prior(state.cid)
    ctx += seen                                   # damage it actually did to us this match
    return round(base + ready + imminent + ctx, 2)



_REPLAY = {'mtime': None, 'pref': {}}


def replay_target_prior(cid):
    """2026-11-29 (user: 리플레이 60경기 반영): how much more than chance 심판자 3+ players hit this monster with a
    single-target attack while it was alive (data-reference/replay-target-pref.json, tools/claude/replay_target_pref.py).
    This is the top players' judgement, not our results, so it is kept apart from threat_adj (옥절 outcome learning).
    weight x (shrunk ratio - 1), shrunk with `prior` expected picks, capped at +-cap."""
    import json, os
    path = Path(__file__).resolve().parents[1] / 'data-reference/replay-target-pref.json'
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return 0.0
    if _REPLAY['mtime'] != mtime:
        try:
            _REPLAY['pref'] = json.loads(path.read_text(encoding='utf-8')).get('pref', {})
        except (OSError, ValueError):
            _REPLAY['pref'] = {}
        _REPLAY['mtime'] = mtime
    row = _REPLAY['pref'].get(str(cid))
    if not row:
        return 0.0
    chosen, _, expected = row
    k = w('replay_prior.shrink', 4.0)
    ratio = (chosen + k) / (expected + k)
    cap = w('replay_prior.cap', 6.0)
    return round(max(-cap, min(cap, w('replay_prior.weight', 6.0) * (ratio - 1))), 2)


_SKILL_KB = {}


def skill_deals_damage(cid, slot):
    """2026-11-29 (user: 왜 퓨어바닐라 쿠키가 가장 높나): only an active attacking skill can cause our HP loss.
    A passive proc banner (쿠키 skill 3 '달콤살벌한 맛(패시브)') or a pure heal/shield/buff skill got an equal share of
    the loss and made a support look like the main dealer. Unknown cid/slot -> True (keep old behaviour)."""
    if not _SKILL_KB:
        try:
            _SKILL_KB.update(json.loads((Path(__file__).resolve().parents[1] / 'data-reference/skill-kb.json')
                                        .read_text(encoding='utf8')).get('monsters', {}))
        except Exception:
            return True
    m = _SKILL_KB.get(str(cid))
    if not m or slot is None:
        return True
    sk = next((x for x in m.get('skills', []) if x.get('slot') == slot), None)
    if sk is None:
        return True
    return bool('attack' in (sk.get('roles') or ()) and not sk.get('passive'))
