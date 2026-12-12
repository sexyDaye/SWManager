"""Deterministic local policy. No screen, process, mouse, network or model calls."""
from collections import Counter
from functools import lru_cache
import json
import logging
import math
from pathlib import Path
from swmanager.world_arena import Controller
from .matchups import describe, responses

def _names(values):
    return {str(v).lower().replace('_','').replace(' ','') for v in values or ()}


def is_invincible(unit):
    return bool(_names(unit.buffs) & {'invincible','invincibility'})


def is_damage_protected(unit):
    # Defend is a separate buff: the defended target receives no damage.
    # Ordinary HP shields and monster species do not imply this protection.
    return bool(_names(unit.buffs) & {'invincible','invincibility','defend'})


def is_blocked_cooldown_attack(skill,unit):
    if not (skill.get('damage') is True and skill.get('slot',1)>1 and is_damage_protected(unit)):
        return False
    # The compiled damage flag can include indirect DOT/control skills
    # (Celia 1647). Require positive direct-attack scaling before withholding
    # a cooldown; an empty formula is not proof that an attack is present.
    if not (skill.get('multiplier_formula') or skill.get('scales_with')):return False
    for effect in skill.get('effects',()):
        if effect.get('self'):continue
        # Canonical strip and ignore-damage-reduction effects can address the
        # buff. Attack-role labels alone do not make a control skill damage.
        if effect.get('role')=='strip':return False
        if effect.get('id')==65 and not effect.get('conditional'):return False
    return True


def has_defense_break(unit):
    return bool(_names(unit.debuffs) & {'defensebreak','defbreak','defensedown'})


LOW_HP_FIRST=.30   # user 2026-11-20 "Low HP first": a finishable enemy beats a defense break
DEFENSE_BREAK_FACTOR=.5   # a defense-broken enemy takes about twice the damage
NEUTRAL_DANGER=20.0       # an enemy whose monster is not identified


@lru_cache(maxsize=1)
def target_roles():
    """data-reference/target-roles.json (tools/build_target_roles.py): roles, danger, survival."""
    path=Path(__file__).resolve().parents[1]/'data-reference/target-roles.json'
    try:
        return json.loads(path.read_text(encoding='utf8')).get('monsters',{})
    except (OSError,ValueError):
        return {}


def dealer_ids():
    return frozenset(k for k,v in target_roles().items() if 'dealer' in v.get('roles',()))


def role_of(u):
    cid=getattr(u,'com2us_id',None)
    return target_roles().get(str(cid)) if cid is not None else None


def is_dealer(u):
    r=role_of(u)
    return bool(r and 'dealer' in r.get('roles',()))


def danger(u):
    """Kill-priority weight: identified monsters by role + data danger, others neutral.
    Design 26 (2026-11-25, user "켜고 실전 반영"): with weights kill_priority.enabled the default
    kill priority (tier + dealer kit + damage rune build + utility + mechanics) is used on the same
    scale (15 + 0.35 x score; classes S+>=55, S>=34, A>=26, B>=18)."""
    cid=getattr(u,'com2us_id',None)
    if cid is not None:
        from rta_local import threat
        if threat.kp_enabled() and str(cid) in threat.kill_priority():
            # 2026-11-25 23:45 user: "20 40 20 20 이 있다면 40을안치고 20을 치는경우가 많음".
            # The overlay shows the live threat (base + ready skills + buffs) but the kill order used
            # the base alone (e.g. Woosa 42.8 on screen = S, 25.7 here = B, the same class as an
            # unidentified 20), so a lower-HP unidentified enemy won. Use the same live threat.
            st=threat.EnemyState(str(getattr(u,'uid',None) or getattr(u,'id','')),str(cid))
            hp=u.hp if isinstance(u.hp,(int,float)) and math.isfinite(u.hp) else 1.0
            try:
                return float(threat.threat(st,hp=hp,buffs=tuple(u.buffs or ()),debuffs=tuple(u.debuffs or ()),
                                           second_form=in_second_phase(u),turns=getattr(u,'status_turns',None) or None))
            except Exception:
                return float(threat.base_danger(cid))
    r=role_of(u)
    return float(r.get('danger',r.get('weight',NEUTRAL_DANGER))) if r else NEUTRAL_DANGER


def has_soul_protection(u):
    return bool(_names(u.buffs) & {'soulprotection'})


def has_endure(u):
    return bool(_names(u.buffs) & {'endure'})


@lru_cache(maxsize=1)
def skill_kb():
    path=Path(__file__).resolve().parents[1]/'data-reference/skill-kb.json'
    try:
        return json.loads(path.read_text(encoding='utf8')).get('monsters',{})
    except (OSError,ValueError):
        return {}


def mechanics_of(u):
    cid=getattr(u,'com2us_id',None)
    return (skill_kb().get(str(cid)) or {}).get('mechanics',{}) if cid is not None else {}


def in_second_phase(u):
    return bool(_names(u.buffs) & {'secondphase'})


def effective_hp(u):
    hp=u.hp*(DEFENSE_BREAK_FACTOR if has_defense_break(u) else 1.0)
    # Design 25 §14: shield / defense up make it tankier, brand / bomb / unrecoverable easier.
    from rta_local.status_catalog import effects
    fx=effects(u.buffs,[d for d in u.debuffs if str(d).lower().replace('_','') not in {'defensebreak','defbreak','defensedown'}],
               getattr(u,'status_turns',None))
    hp*=fx['ehp']
    # Design 24: the dismounted rider (second phase) is the real, easier kill.
    return hp*.5 if in_second_phase(u) else hp


def finishable(u):
    """Case: low effective HP and nothing that keeps it alive (soul protection revives,
    endure cannot die). A monster that revives itself (self_revive / fatal_survival) is still
    finished: the first kill spends its revive."""
    if effective_hp(u)>LOW_HP_FIRST or has_soul_protection(u) or has_endure(u):
        return False
    # 2026-11-27 20:45 옥절 30th: 올리버 at 21-27% with reflect + shield took every hit for 5 turns (no drop, the
    # reflect hurt us) while 렉시 one-shot 랙돌. A reflecting enemy is not a 'finish now' target; it keeps its
    # class order (priority_rank already moves reflect/counter one class down).
    from rta_local.status_catalog import effects
    return 'reflect' not in effects(u.buffs,u.debuffs)['avoid']


# 2026-11-25 23:50: S+ (>=55 live threat: core dealers / revivers with skills ready, e.g. Oliver 67,
# Vanessa 64) so they are not ordered by HP alone against a 40-threat S enemy.
CLASS_FLOORS=((55,4),(34,3),(26,2),(18,1))   # S+, S, A, B; below = C (0)
TOP_CLASS=CLASS_FLOORS[0][1]


_KIT_COUNTER={}


def kit_counter(cid):
    """2026-11-30 11:30 (user: 라간 계속 때리는 게 맞나, 피가 얼마 없는데 라간은 계속 반격): a kit that counters when IT is
    attacked, always (passive: 라이카, Jager) or while a skill is on cooldown (라간 s3, 홍화 …), has no buff icon, so the
    reflect/counter demotion never applied — 옥절 4584b383 hit 라간 10 turns with his counter live. Excluded: counters for
    OTHER allies being hit (손행자) and timed counters after a skill (조세핀, 엘레노어: their buff icon is read)."""
    key=str(cid)
    if key not in _KIT_COUNTER:
        import re
        from rta_local.threat import knowledge
        kb,_,_=knowledge()
        found=False
        for sk in (kb.get(key) or {}).get('skills',[]):
            t=sk.get('text_ko') or ''
            m=re.search(r'공격(을)?\s*받으면[^.]{0,40}반격',t)
            if not m or '다른 아군이' in t[max(0,m.start()-10):m.start()]:continue
            if '사용하지 않아도' in t or '쿨타임 상태에서' in t:
                found=True;break
        _KIT_COUNTER[key]=found
    return _KIT_COUNTER[key]


def priority_rank(u):
    """S=3 A=2 B=1 C=0 from danger; a defense-broken enemy moves up one class."""
    d=danger(u)
    rank=next((r for floor,r in CLASS_FLOORS if d>=floor),0)
    rank=min(TOP_CLASS,rank+1) if has_defense_break(u) else rank
    if _names(u.buffs) & {'loaded'}:
        rank=min(TOP_CLASS,rank+1)  # design 24 stage 5: its big skills are ready again
    # 2026-11-30 15:20 (user: 수집한 경기 개선작업; 심판자 3 replays): top players' single-target picks follow the lowest
    # HP enemy (45%) far more than our static class (26%, below chance). A damaged enemy (effective HP <=
    # kill.low_hp_class_bump, 0 = off) counts one class higher: agreement 33% -> 38% on held replay picks, and a full-HP
    # S+ still beats full-HP lower classes (design 26 2026-11-30 15:30). Effective HP, so a defense-broken enemy (eHP
    # halved) still leads a plain one above 30% (user 11-20 rule); not for reflect/counter enemies (they stay demoted);
    # only for base class A and up, so an unidentified/B enemy with defense break stays below an S (design 26 11-25).
    from rta_local.status_catalog import effects
    cid=getattr(u,'com2us_id',None)
    hurts_us=bool(effects(u.buffs,u.debuffs)['avoid'] & {'reflect','counter'}) or (cid is not None and kit_counter(cid))
    from rta_local.weights import w as _w
    bump=_w('kill.low_hp_class_bump',.60)
    base_rank=next((r for floor,r in CLASS_FLOORS if d>=floor),0)
    if (bump and base_rank>=2 and not hurts_us and isinstance(u.hp,(int,float)) and math.isfinite(u.hp)
            and 0<=effective_hp(u)<=bump):
        rank=min(TOP_CLASS,rank+1)
    if hurts_us:
        rank=max(0,rank-1)          # design 25 §14: hitting it hurts us (reflect / counter) -> later
    elif _w('kill.shield_demote',True) and 'shield' in _names(u.buffs):
        # 2026-12-09 옥절 재계획 1 (docs/okjeol/season-end-plan-20261209.md): 옥절 hit a shielded enemy in 642 turns
        # (median target HP change 0, those 107 games 38% won). With a shielded and an unshielded enemy alive, top
        # players' replays pick the shielded one 20-22% (random 45%, tools/claude/replay_winner_diff.py 'shielded'),
        # our engine 34%. One class later, like reflect; a finishable shielded enemy is still finished (kill_tier 0).
        rank=max(0,rank-1)
    burst=mechanics_of(u).get('low_hp_burst')
    if burst and burst.get('threshold',.3)<effective_hp(u)<=.55:
        # Dragon Knight type: hitting it from here only drops it under its burst threshold
        # (stronger, ignores DEF) without killing it — pushed to the last class (design 24,
        # user: "30%를 못깎으면 우선순위에서 후순위로 밀려나던지").
        rank=0
    return rank


def kill_tier(u):
    """0 = finish now, 1 = everything else (ordered by class)."""
    return 0 if finishable(u) else 1


def kill_value(u):
    """2026-11-26 09:23 (8th match): inside one class the lower HP won outright — Eleanor 39 at 98%
    was hit over Tessarion 48 at 99% (user: "점수높은거부터 치는것도아니고"). Threat per remaining
    effective HP: danger / (0.4 + 0.6 x eHP). 48@99% = 48.3 beats 39@98% = 39.8, while a half-dead
    39@53% = 54 is still finished first. Defense break is already inside eHP."""
    ehp=min(1.0,max(0.0,effective_hp(u)))
    return danger(u)/(0.4+0.6*ehp)


def learned_target_score(u):
    """Design 34 B3: linear score fitted on 심판자3 replay target choices (held-out 44% vs kill classes 31%).
    Top players pick by remaining HP and defense break; the static threat weight came out ~0."""
    ehp=min(1.0,max(0.0,effective_hp(u)))
    return -.644*ehp-.48*(ehp<=.30)+.173*has_defense_break(u)+.006*danger(u)/50


def kill_key(u):
    if kill_tier(u)==0:
        return (0,0,0,effective_hp(u),u.id)
    from rta_local.weights import w as _w
    if _w('kill.learned_ranker',False):
        # reflect/counter and low-HP-burst kits keep their demotion (priority_rank 0/-1 cases) ahead of the score
        demoted=priority_rank(u)==0 and danger(u)>=CLASS_FLOORS[-1][0]
        return (1,int(demoted),-round(learned_target_score(u),4),effective_hp(u),u.id)
    return (1,-priority_rank(u),-round(kill_value(u),3),effective_hp(u),u.id)


def kill_order(candidates):
    """Case-by-case kill order (user 2026-11-09/11-20, roles and danger 2026-11-25):

    1. Invincible/defended enemies are skipped while any other enemy can be hit.
    2. Finish: effective HP (defense break halves it) <= 30% and no soul protection/endure,
       lowest effective HP first. A self-reviving monster is still finished (spends its revive).
    3. Then priority class from danger (target-roles.json: S reviver/dealer … C), a
       defense-broken enemy counting one class higher; unidentified enemies are class B.
    4. Within a class: defense-broken first, then lowest effective HP.
    5. If every enemy is protected, the same order applies to all of them.
    """
    eligible=[u for u in candidates if u.alive and u.selectable and math.isfinite(u.hp) and 0<=u.hp<=1]
    hittable=sorted((u for u in eligible if not is_damage_protected(u)),key=kill_key)
    shielded=sorted((u for u in eligible if is_damage_protected(u)),key=kill_key)
    # 2026-11-29 (user: 오컬트처럼 평타에 수면 … 수면 건 애를 건드리면 깨어나 비효율): a sleeping enemy loses its turns
    # while untouched; any hit wakes it. It goes after every other hittable enemy unless it can be finished now.
    awake=[u for u in hittable if not is_asleep(u) or kill_tier(u)==0]
    asleep=[u for u in hittable if u not in awake]
    hittable=awake+asleep
    return hittable+shielded if hittable else shielded


def is_asleep(u):
    return bool(_names(getattr(u,'debuffs',None)) & {'sleep','debuffsleep'})


def target_order(candidates,relative_gap=.05,critical_hp=.5,account=None):
    """Kept for callers; the order is the single user kill policy."""
    return kill_order(candidates)


@lru_cache(maxsize=1)
def target_traits():
    path=Path(__file__).resolve().parents[1]/'data-reference/target-traits.json'
    try:
        data=json.loads(path.read_text(encoding='utf8'))
    except FileNotFoundError:
        return {}
    return data.get('monsters',data)


FOCUS_HP_TOLERANCE=.02
# 2026-11-27 08:48 (user: "계속 숫자가 왔다갔다하면서 다른거치는것도있네 이것도 수정해요"): live threat swings with skill
# readiness (슈타르크 56 -> 41 -> 56) and 3% switched the target on every swing. The focus now stays unless another
# enemy in the same class is clearly (20%) better.
FOCUS_VALUE_TOLERANCE=.20
# 2026-11-27 20:30 (옥절 28th ae681aff, user: "물뇌제가 풍오공보다 높을때가 많은데 왜 타겟팅은 계속 풍오공 고정이야"):
# 볼베르크 stayed ~10% above the focused 손행자 for 12 turns and never crossed 20%. A challenger that beats the focus
# by FOCUS_SWITCH_MARGIN on FOCUS_SWITCH_TURNS consecutive own turns takes the focus; a one-turn swing does not.
FOCUS_SWITCH_MARGIN=.05
FOCUS_SWITCH_TURNS=2
FOCUS_MISSING_WAIT=1.5      # s: a focus hidden by an effect is waited for, not replaced at once
FOCUS_MISSING_ALIVE_HP=.30  # only when it was last seen above this HP (a low one may simply have died)
# 2026-12-01 design 33: as second picker, 30 of 옥절's 77 opening picks were made while the opponent's first pick was on
# screen but not yet identified (it was named ~1 s later). An opponent slot without a name holds our pick this long.
DRAFT_OPPONENT_NAME_WAIT=3.0
# 2026-12-04 pick-plan 1단계: within this many seconds of our pick turn's first verified frame an off-page first choice
# is always sought (a seek takes 2.6 s median; the game's pick clock is ~30 s, 12-04 00:09 lost a pick after 35 s idle).
DRAFT_SEEK_BUDGET=10.0
# 2026-12-05 09:15 (user: "스크롤 안하고있던데 스크롤이슈도 고치고"): 옥절 bda2678b scrolled right for 벨라쥬엘 17012 and
# judged the page from the first frame after the swipe — 10 of 22 tiles unread (still 'pool_verified' with 12) — so it
# scrolled back and logged 'not found on either page'; the same saved page reads 17012 offline. After a swipe, a page
# with more than POOL_SETTLE_UNKNOWN unread tiles is re-read for up to POOL_SETTLE_WAIT seconds before it counts.
POOL_SETTLE_WAIT=1.5
POOL_SETTLE_UNKNOWN=2


def draft_names_pending(frame):
    """A pick frame shows more opponent picks than it has named (and we have not started selecting)."""
    opp_slots=len(frame.get('opponent') or ())
    named=len([v for v in (frame.get('monster_ids') or {}).values() if v])
    return opp_slots>named and not frame.get('tentative')
# 2026-11-27 15:15 (옥절 7th match dfbeda01, lost): 차우 (D1, threat 49-60) was hit all match and healed back 56%->98%,
# 53%->98% while 안젤라 dealt 72% of the damage. An enemy pushed to <=70% that returns to >=90% twice in one match
# out-heals our damage: it goes behind the other hittable enemies for the rest of the match (finish range excepted).
HEAL_REBOUND_LOW=.70
HEAL_REBOUND_HIGH=.90
HEAL_REBOUND_COUNT=2
HEAL_REBOUND_FRAMES=2


def note_heal_rebounds(focus,enemies):
    """Track per-enemy lowest HP since its last recovery; count recoveries from <=70% to >=90%.
    Returns the uids whose count just reached HEAL_REBOUND_COUNT."""
    # A dip counts only when seen on >= 2 frames: replaying 162 matchlogs, one-frame HP misreads (해강 .22 -> .94,
    # old phantom bars) looked like heals; a real dip lasts many frames.
    lows=focus.setdefault('hp_low',{});seen=focus.setdefault('hp_low_n',{});rebounds=focus.setdefault('rebounds',{});reached=[]
    for u in enemies or ():
        uid=u.get('uid');hp=u.get('hp')
        if not uid or not isinstance(hp,(int,float)) or not 0<=hp<=1:continue
        low=min(lows.get(uid,hp),hp);n=seen.get(uid,0)+(1 if hp<=HEAL_REBOUND_LOW else 0)
        if hp>=HEAL_REBOUND_HIGH:
            if low<=HEAL_REBOUND_LOW and n>=HEAL_REBOUND_FRAMES:
                rebounds[uid]=rebounds.get(uid,0)+1
                if rebounds[uid]==HEAL_REBOUND_COUNT:reached.append(uid)
            low,n=hp,0
        lows[uid]=low;seen[uid]=n
    return reached


# 2026-12-01 09:44 (희옥 aa54e580, lost, 36 turns): 간달프 (+안젤라 heals) was hit on 24 turns while swinging
# 45%->86%; it never reached the 70%->90% rebound pattern above. Replaying 242 audited matches (all accounts,
# mostly 옥절): "8 own turns on the same enemy and it is still within 10% of its HP at the first of them (>30%)"
# fired in 40 matches (28 lost); the target died within 4 more turns in only 5. Same consequence as a heal
# rebound: the enemy goes behind the other hittable enemies (finish range and protected-only cases excepted).
FOCUS_STALL_HITS=8
FOCUS_STALL_PROGRESS=.10
FOCUS_STALL_MIN_HP=.30


def note_focus_progress(focus,uid,hp,token=None):
    """Count our target turns on one enemy (once per turn token); True when it just became stalled."""
    if not uid or not isinstance(hp,(int,float)) or not 0<=hp<=1:return False
    p=focus.setdefault('progress',{}).setdefault(uid,{'start':hp,'n':0})
    token=None if token is None else str(token)
    if token is not None and p.get('token')==token:return False   # same turn re-dispatched (target rebind)
    p['token']=token;p['n']+=1
    if (not p.get('stalled') and p['n']>=FOCUS_STALL_HITS and hp>FOCUS_STALL_MIN_HP
            and hp>=p['start']-FOCUS_STALL_PROGRESS):
        p['stalled']=True;return True
    return False


def heal_futile(context):
    context=context or {}
    return ({uid for uid,n in (context.get('rebounds') or {}).items() if n>=HEAL_REBOUND_COUNT}
            |{uid for uid,p in (context.get('progress') or {}).items() if isinstance(p,dict) and p.get('stalled')})


HARD_CONTROL={'stun','freeze','sleep'}


def control_spread_target(ranked,skill):
    """2026-11-29 (user: cc기는 위협적인 몬스터들한테 나눠 쓰는 게 효율적일 때도 있다).
    A single-target disable (stun/freeze/sleep, chance >= 50%) is not wasted on the kill target when that target can not
    be finished now: sleep goes to the most dangerous awake enemy other than the kill target (our next hit would
    wake it); other disables go to the most dangerous free enemy when the kill target is already disabled or immune.
    Returns the unit to hit, or None to keep the normal kill order."""
    if not skill or skill.get('aoe') or not ranked:return None
    names=set()
    for e in skill.get('effects') or ():
        if e.get('role')!='control' or e.get('self') or e.get('conditional'):continue
        chance=e.get('chance')
        if chance is not None and chance<50:continue
        names.add(str(e.get('name','')).lower().replace(' ',''))
    names&=HARD_CONTROL
    if not names:return None
    best=ranked[0]
    if kill_tier(best)==0:return None                     # a kill now is worth more than a disable
    def controlled(u):return bool(_names(getattr(u,'debuffs',None))&HARD_CONTROL)
    def immune(u):return bool(_names(getattr(u,'buffs',None))&{'immunity'})
    free=[u for u in ranked if not is_damage_protected(u) and not immune(u) and not controlled(u)]
    if names=={'sleep'}:
        others=[u for u in free if u is not best]
        return max(others,key=danger) if others else None
    if controlled(best) or immune(best):
        return max(free,key=danger) if free else None
    # 2026-11-29 20:10 (user: 리플레이 60경기 공부 → 로직 수정): in recorded 심판자 3 replays a single-target hard CC
    # went to an enemy OTHER than the side's current focus 22 of 26 times (85%); the focus keeps taking the damage
    # skills while the next most dangerous free enemy is held. When the kill target can not be finished now, a
    # single-target hard CC goes to the most dangerous free enemy other than the kill target (if there is one).
    from rta_local.weights import w as _w
    if _w('replay_prior.cc_spread',True):
        others=[u for u in free if u is not best]
        return max(others,key=danger) if others else None
    return None


def focus_target_order(candidates,context,skill=None):
    """kill_order, keeping the current focus only when it is effectively tied.

    HP bars are read from pixels; a focus within FOCUS_HP_TOLERANCE of the
    best target in the same tier is kept so damage is not split by noise.
    The previous rule kept the focus until another enemy fell below 12%,
    which left nearly dead enemies alive (user report 2026-11-09).
    """
    ranked=kill_order(candidates)
    if not ranked:return []
    futile=heal_futile(context)
    if futile:
        moved=[u for u in ranked if u.uid in futile and kill_tier(u)!=0]
        keep=[u for u in ranked if u not in moved]
        if moved and keep and not is_damage_protected(keep[0]):
            ranked=keep+moved
    spread=control_spread_target(ranked,skill)
    if spread is not None:
        return [spread]+[u for u in ranked if u is not spread]
    focus_uid=context.get('target_uid')
    focused=next((u for u in ranked if focus_uid is not None and u.uid==focus_uid),None)
    best=ranked[0]
    if skill and 'strip' in (skill.get('roles') or ()):
        # A strip removes the protection: aim it at the most dangerous protected enemy.
        # Invincible/defend stay skipped (user rule); soul protection and endure do not block damage.
        guarded=[u for u in ranked if not is_damage_protected(u) and (has_soul_protection(u) or has_endure(u))]
        if guarded:
            top=max(guarded,key=danger)
            return [top]+[u for u in ranked if u is not top]
    if focused is best:
        reset_challenger(context)   # the focus leads again this turn: a streak must start over
        return ranked
    if (focused is None or focused.uid in futile or is_damage_protected(focused)!=is_damage_protected(best)
            or (is_asleep(focused) and kill_tier(focused)!=0)
            or kill_tier(focused)!=kill_tier(best)
            or kill_key(focused)[:2]!=kill_key(best)[:2]
            or kill_value(focused)<kill_value(best)*(1-FOCUS_VALUE_TOLERANCE)):
        return ranked
    if challenger_persists(context,focused,best):
        return ranked
    return [focused]+[u for u in ranked if u is not focused]


def reset_challenger(context):
    state=(context or {}).get('switch');turn=(context or {}).get('turn')
    if isinstance(state,dict) and turn is not None and state.get('turn')!=turn:
        state.update(uid=None,focus=None,count=0,turn=turn)


def challenger_persists(context,focused,best):
    """True once `best` has beaten the kept focus by FOCUS_SWITCH_MARGIN on FOCUS_SWITCH_TURNS consecutive own turns.
    State lives in context['switch'] (shared with the controller's focus memory); one count per turn."""
    state=(context or {}).get('switch')
    turn=(context or {}).get('turn')
    if not isinstance(state,dict) or turn is None:
        return False
    better=kill_value(best)>kill_value(focused)*(1+FOCUS_SWITCH_MARGIN)
    if state.get('turn')!=turn:
        if better and state.get('uid')==best.uid and state.get('focus')==focused.uid:
            state['count']=state.get('count',0)+1
        elif better:
            state.update(uid=best.uid,focus=focused.uid,count=1)
        else:
            state.update(uid=None,focus=None,count=0)
        state['turn']=turn
    elif not better and state.get('uid')==best.uid:
        pass   # inside one turn the first reading decides (pixel/threat noise)
    if state.get('uid')==best.uid and state.get('count',0)>=FOCUS_SWITCH_TURNS:
        logging.getLogger('swmanager').info('focus switch: %s beat focus %s on %d own turns (+%d%%)',
            best.uid,focused.uid,state['count'],round(100*(kill_value(best)/max(1e-6,kill_value(focused))-1)))
        return True
    return False

def write_draft_reason(account, record):
    """Append one draft decision with its reasons to data-runtime/draft-reasons/YYYYMMDD.jsonl
    (user 2026-11-26 "대응근거는 항상 기록에 남기도록해"). Never raises into the draft.
    2026-11-30 17:35: frame-replay tests (match_id 'replay') wrote 23 lines into the real files, which feed
    meta_stats.bracket_opponents and the draft analysis; nothing is written while unittest runs (live code never
    imports it)."""
    import sys as _sys
    if 'unittest' in _sys.modules:
        return
    try:
        import time as _t
        out = Path(__file__).resolve().parents[1] / 'data-runtime' / 'draft-reasons' / (_t.strftime('%Y%m%d') + '.jsonl')
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'account': account, 'at': _t.time(), **record}, ensure_ascii=False, default=str) + '\n')
    except Exception:
        logging.getLogger('swmanager').exception('%s draft reason write failed', account)


@lru_cache(maxsize=1)
def draft_tiers():
    path = Path(__file__).resolve().parents[1] / "data-reference/seiishizo-s39.json"
    try:
        data = json.loads(path.read_text(encoding="utf8"))
    except FileNotFoundError:
        return {}
    return {identity: float(tier) for tier, identities in data["tiers"].items()
            for identity in identities}


class DraftPolicy:
    # User-selected account 2 core. A stolen, selected or invisible tile must
    # never become a click target merely because it is listed here.
    # 2026-11-24 user ("옥절계정은 고정픽 제외하고 옥3을 목표로"): account 2's fixed core
    # (Vanessa/Camilla/Gapsoo/Misty, 51-53% over 578 matches) is removed; the data engine picks.
    # 2026-11-27 user (balance patch, design 30): "옥절 계정은 어둠속성 오컬트가 있는데 상향이 많이 된거같아요.
    # 중점적인 픽이 될수있도록해줘요" -> Nicki (16115, S3 now brands all enemies, +8% damage, accuracy awakening)
    # is account 2's one fixed core: secured first whenever it is free; the data engine fills the rest.
    # 2026-12-04 00:1x user ("암니키 꼭 고르는 로직 없애요, 통계대로 유리한 픽만 하도록"): account 2's Nicki core is
    # removed (12-04 00:01 its visible core also blocked the off-page opener seek); Nicki is ranked like any other.
    FIXED_CORE = {
                  # User 2026-11-11 (2nd): the sustain core (Zerath/Artamiel/Manon)
                  # won 8 of 29. Control + damage: 불발(Vanessa), Leona, Celia,
                  # Yuji Itadori, 물선인(Woosa); Pontos is the first replacement
                  # when one is taken. Others fill from the remaining favorites.
                  # 2026-11-13: Pontos (19714) dropped from the forced core:
                  # 5/16 on 11-12, 6/21 overall (account3 average 38%).
                  'account3': ('13812', '21815', '21414', '30415', '18611')}
    # Small prior from the named S39 Guardian S+/S/A rows (2026-11-02).
    # Ambiguous Night Fang/Aragorn rows receive no prior without the element.
    META = frozenset({
        "15714", "35913", "35915", "16811", "15715", "25313", "21811",
        "26113", "31315", "18611", "19712", "15712", "15713", "23711", "13812",
    })
    # Observed S39 Punisher+ core. Only actual owned elemental variants count.
    PUNISHER_CORE = frozenset({"16813", "18611", "28915"})
    PRESSURE = {
        "account1": frozenset({"14714", "30414", "35913", "35915", "16611"}),
        "account2": frozenset({"26113", "31112", "16811", "35913", "16611", "21112"}),
    }
    BAN_MIN_KNOWN = 3
    THREAT_WEIGHT = {
        "speed_cap": 18, "atb_cap": 12, "revive": 10, "protection": 6,
        "strip": 6, "lockout": 7, "speed_damage": 8, "burst": 10,
        "control_react": 6, "debuff_react": 6, "passive": 4,
        # 2026-11-26 design 28 (user: "디버프가 많은데 면역이 충분하지 않으면 디버프를 밴"): debuff and tempo
        # threats were at the default 4 and lost to data alone.
        "debuff": 8, "team_atb": 9, "opening": 8, "healing": 6, "taunt": 6, "exile": 8,
        "bypass_protection": 7,
        # 2026-11-26 15:19 (옥절 14th match, 라이카 99% of our damage): a counter-attacking kit (50% counter on hit,
        # lifesteal) turns our attacks into its healing when we have no oblivion/seal. Default 4 lost to data.
        "attack_react": 7,
    }
    THREAT_KO = {
        "debuff": "디버프(방깎·폭탄·강화차단)", "lockout": "행동불능·쿨 증가", "strip": "광역 강화 해제",
        "healing": "회복", "protection": "보호(실드·무적·면역)", "revive": "부활", "team_atb": "공격 게이지 증가",
        "opening": "선공", "speed_damage": "속도 비례 딜", "burst": "폭딜(방어 무시)", "bypass_protection": "보호 무시",
        "taunt": "도발", "exile": "전투 이탈", "speed_cap": "속도 제한", "atb_cap": "게이지 제한", "passive": "강한 패시브",
        "control_react": "행동불능 반격", "debuff_react": "디버프 반격", "crit_react": "치명 반격",
        "attack_react": "피격 반격", "buff_punish": "강화 응징", "speed_ramp": "속도 누적", "reflect_debuff": "디버프 반사",
    }
    COVERAGE_SCALE = 2.0
    GAP_FILL_SCALE = .2   # (.3+ let it override 30k-match counter data, test_wa_draft_data) matchup terms already reward answers; this adds the gap view + learned category weights

    @staticmethod
    def category_mult(kind):
        """Per-match learned multiplier for a threat kind (design 28 section 4, power-corrections category_mult)."""
        try:
            from rta_local.match_review import category_mult
            return category_mult(kind)
        except Exception:
            return 1.0

    def coverage(self, enemy_ids, own_ids):
        """Design 28: per enemy threat kind -> sources, pressure, our coverage (0..1), providers, gap."""
        from .matchups import RESPONSES
        enemy_ids = [str(i) for i in enemy_ids if str(i) in self.enemy]
        own_ids = [str(i) for i in own_ids if str(i) in self.own]
        out = {}
        for kind in sorted({k for i in enemy_ids for k in self.enemy[i].threats}):
            sources = [i for i in enemy_ids if kind in self.enemy[i].threats]
            top = max(RESPONSES.get(kind, {}).values(), default=0) or 1
            per = {i: max((w for o, w in RESPONSES.get(kind, {}).items() if o in self.own[i].answers), default=0)
                   for i in own_ids}
            cover = min(1.0, max(per.values(), default=0) / top)
            pressure = (self.THREAT_WEIGHT.get(kind, 4) * self.category_mult(kind)
                        * (1 + .25 * min(len(sources) - 1, 2)))
            out[kind] = {'sources': sources, 'pressure': round(pressure, 2), 'coverage': round(cover, 2),
                         'providers': [i for i, w in per.items() if w >= .5 * top],
                         'gap': round(pressure * (1 - cover), 2)}
        return out

    def coverage_text(self, cov, name=str, limit=4):
        rows = sorted(cov.items(), key=lambda kv: -kv[1]['gap'])[:limit]
        parts = []
        for k, v in rows:
            if v['pressure'] <= 0:
                continue
            who = '·'.join(name(i) for i in v['sources'])
            by = (' ← ' + '·'.join(name(i) for i in v['providers'])) if v['providers'] else ''
            parts.append('%s %d명(%s) 대응 %d%%%s' % (self.THREAT_KO.get(k, k), len(v['sources']), who,
                                                    round(100 * v['coverage']), by))
        return ', '.join(parts)

    # Observed Guardian statistics (rta_local/meta_stats.py), points per win-rate
    # percentage point. 2026-11-09: picks/bans/leaders ignored who the opponent was.
    DATA_WEIGHT = 2.5
    OWN_WEIGHT = .5

    def __init__(self, planner, stats=None):
        from .meta_stats import default_stats
        self.stats = default_stats() if stats is None else stats
        self.fixed_stats = stats is not None    # injected (SWC, tests): use it for every account
        self.tiers = draft_tiers()
        self.monsters = planner.monsters
        self._skills = planner.skills
        self.enemy = {}
        self.own = {}
        for identity, monster in self.monsters.items():
            skills = [planner.skills[str(s)] for s in monster["skill_ids"]]
            self.enemy[identity], self.own[identity] = describe(monster, skills)
        self._rank_picks = lru_cache(maxsize=64)(self._rank_picks)

    def stats_for(self, account):
        # 2026-11-24: account 2 uses the Punisher 2+3 capture (rta_local/meta_stats.ACCOUNT_META).
        if self.fixed_stats:
            return self.stats
        from .meta_stats import account_stats
        return account_stats(account)

    # 2026-11-29 (user: 심판자 3+ 리플레이 밴픽 공부): how often top players ban a monster when it stands among the
    # five (data-reference/replay-ban-pref.json, tools/claude/analyze_replay_drafts.py). Base 1/5, shrunk with 12
    # pseudo-games; e.g. 볼베르크 52/55 -> about +21, 차우 48/126 -> +5, 세아라 58/255 -> +1, never-banned -> about -3.
    REPLAY_BAN_WEIGHT = 30
    REPLAY_BAN_PRIOR = 12
    _replay_ban = {'mtime': None, 'rows': {}}

    def replay_ban_pref(self, identity):
        import json, os
        path = Path(__file__).resolve().parents[1] / 'data-reference/replay-ban-pref.json'
        cache = DraftPolicy._replay_ban
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return 0.0
        if cache['mtime'] != mtime:
            try:
                cache['rows'] = json.loads(path.read_text(encoding='utf-8')).get('ban_fielded', {})
            except (OSError, ValueError):
                cache['rows'] = {}
            cache['mtime'] = mtime
        bans, fielded = cache['rows'].get(str(identity), (0, 0))
        if not fielded:
            return 0.0
        rate = (bans + .2 * self.REPLAY_BAN_PRIOR) / (fielded + self.REPLAY_BAN_PRIOR)
        return self.REPLAY_BAN_WEIGHT * (rate - .2)

    # 2026-11-29 22:40 (user: '먼저 잃는' 원인부터): in 91 옥절 matches the side that lost a unit first won 36% (we kill
    # first: 76%), and 바네사 died first in 9 of her 26 matches (35%, others 5-19%) with a 41% win rate.
    # data-runtime/okjeol-first-death.json (tools/claude/okjeol_first_death.py) -> penalty
    # FIRST_DEATH_WEIGHT x (shrunk first-death rate - 0.15), shrunk with 8 pseudo-matches at 15%. 옥절 data, 옥절 draft only.
    FIRST_DEATH_WEIGHT = 20
    _first_death = {'mtime': None, 'rows': {}}

    def first_death_penalty(self, identity):
        import json, os
        path = Path(__file__).resolve().parents[1] / 'data-runtime/okjeol-first-death.json'
        cache = DraftPolicy._first_death
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return 0.0
        if cache['mtime'] != mtime:
            try:
                cache['rows'] = json.loads(path.read_text(encoding='utf-8')).get('first_death', {})
            except (OSError, ValueError):
                cache['rows'] = {}
            cache['mtime'] = mtime
        dead, games = cache['rows'].get(str(identity), (0, 0))
        rate = (dead + .15 * 8) / (games + 8)
        return max(0.0, self.FIRST_DEATH_WEIGHT * (rate - .15))

    # 2026-12-01 (user: "천상계가 갑수 선픽을 하던? … 상대방 보고 계산해서 픽"): design 33 stage 4.
    # 1) Opener = what 심판자3 players actually open with (replay ban screens, team slot 0 = first pick; 2,300 teams):
    #    세아라 123, 바네사 110, 올리버 74, 해강 65 … 갑수 17, 16615 6. Our opener_safety ranked 16615/갑수 on top (a
    #    popular monster has a lower average matchup because players counter it) -> 옥절 opened 갑수 42 / 16615 24 of 89.
    # 2) After an opponent pick is visible, the matchup data (Lucksack vs) is the only draft signal that predicts winners:
    #    1,150 심판자3 replays AUC 0.56-0.57 (monster base win rate 0.49), 옥절's own final matchup margin AUC 0.656 over
    #    163 matches, while our picks were vs-best among the six logged candidates only 24% (161/683).
    _first_pick = {'mtime': None, 'rows': {}}
    OPENER_WR_PRIOR = 30

    def replay_first_pick(self, identity):
        import os
        path = Path(__file__).resolve().parents[1] / 'data-reference/replay-first-pick.json'
        cache = DraftPolicy._first_pick
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return None
        if cache['mtime'] != mtime:
            try:
                cache['rows'] = json.loads(path.read_text(encoding='utf-8')).get('first_pick', {})
            except (OSError, ValueError):
                cache['rows'] = {}
            cache['mtime'] = mtime
        return cache['rows'].get(str(identity))

    def opener_score(self, identity, account=None):
        """log(1 + top players' first picks) + 4 x shrunk first-pick win delta + 옥절's own record (small)."""
        import math
        row = self.replay_first_pick(identity) or (0, 0, 0)
        n, w = row[0], row[1]
        delta = (w - .5 * n) / (n + self.OPENER_WR_PRIOR)
        own = self.stats_for(account).own_delta(account, identity) if account else 0.0
        return math.log1p(n) + 4 * delta + 3 * own

    def opener_order(self, available, account=None):
        return sorted(available, key=lambda i: -self.opener_score(i, account))

    # 2026-12-03 14:4x design 34 §7.12-1 (user: "상대방 A 픽 → 사용자가 B·C … 그 픽을 했을 때 승률", "대응 승률표도 바로 켜서"):
    # win delta of m picked AFTER the opponent's e was visible, from the pick order of 빨1~3 replays
    # (data-reference/replay-response-pick.json, rebuilt every learning cycle by tools/ml/response_pick.py --cycle).
    # Each pair is shrunk with REPLY_K pseudo-games toward 50%, so it counts more as its games grow (12 games ~ 0.4 of
    # the raw delta, 100 games ~ 0.8), and capped at ±REPLY_CAP so one lucky small pair cannot flip a pick.
    # Weight draft.reply_extra 2.8 = joint fit with the visible-opponent matchup (0.267) x that term's weight 10.5.
    # Five-fold winner AUC: Lucksack data 0.582 -> + replies 0.591 (2,543 matches). Replays are other players' matches,
    # so every account uses it (the 11-25 outcome rule covers our own results).
    REPLY_K = 20.0
    REPLY_CAP = .10
    REPLY_PATH = Path(__file__).resolve().parents[1] / 'data-reference/replay-response-pick.json'
    _reply = {'mtime': None, 'path': None, 'rows': {}}

    def reply_table(self):
        import os
        path = self.REPLY_PATH
        cache = DraftPolicy._reply
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return {}
        if cache['mtime'] != mtime or cache.get('path') != str(path):
            cache['path'] = str(path)
            try:
                cache['rows'] = json.loads(path.read_text(encoding='utf-8')).get('reply', {})
            except (OSError, ValueError):
                cache['rows'] = {}
            cache['mtime'] = mtime
        if self.__dict__.get('_reply_seen') != mtime:     # a rebuilt table invalidates this instance's cached rankings
            self._reply_seen = mtime
            clear = getattr(self._rank_picks, 'cache_clear', None)
            if clear:
                clear()
        return cache['rows']

    def reply_extra(self):
        from rta_local.weights import w as _w
        return float(_w('draft.reply_extra', 2.8))

    def reply_pairs(self, identity, opponents):
        rows = self.reply_table()
        return {str(e): tuple(rows[str(e)][str(identity)]) for e in set(map(str, opponents))
                if str(identity) in rows.get(str(e), {})}

    def reply_value(self, identity, opponents):
        total = 0.0
        for n, wins in self.reply_pairs(identity, opponents).values():
            if n:
                total += max(-self.REPLY_CAP, min(self.REPLY_CAP, (wins - .5 * n) / (n + self.REPLY_K)))
        return 100 * self.reply_extra() * total

    def vs_extra(self):
        from rta_local.weights import w as _w
        return float(_w('draft.vs_extra', 8.0))

    def own_ban_value(self, identity, account):
        """2026-12-04 (user "지금 적용", qa-native/okjeol-loss-20261204): ban the opponents 옥절 loses to when they stay.
        -100 x draft.own_ban x shrunk own record against `identity` (옥절 data only, every account reads it)."""
        from rta_local.weights import w as _w
        if not account:
            return 0.0
        stats = self.stats_for(account)
        if not hasattr(stats, 'own_enemy_delta'):
            return 0.0
        # 3.0: stored 옥절 bans with 안젤라 among the five: banned 3/25 -> 11/25, other bans nearly unchanged
        # (qa-native/okjeol-loss-20261204/ban_replay*.out); same size as opener_score's 3 x own record.
        return -100 * float(_w('draft.own_ban', 3.0)) * stats.own_enemy_delta(account, identity)

    def syn_extra(self):
        # matchup weight in total = DATA_WEIGHT 2.5 + vs_extra 8 = 10.5; synergy 1.5x that = 15.75 -> extra 13.25
        from rta_local.weights import w as _w
        return float(_w('draft.syn_extra', 13.0))

    def meta_prior(self, identity):
        # The author score is a small tie-breaker, alongside the observed
        # Guardian prior. An unscored or missing monster still has full mechanics.
        return 3 * (identity in self.META) + max(0, self.tiers.get(identity, 0) - 70) / 15

    def enemy_counts(self, opponents):
        return Counter(kind for identity in set(opponents) if identity in self.enemy
                       for kind in self.enemy[identity].threats)

    @staticmethod
    def matchup_value(counts, answers):
        values = responses(counts, answers)
        value = sum(weight * (1 + .25 * min(counts[kind] - 1, 2))
                    for kind, weight in values.items())
        # A shield or immunity by itself does little against repeated removal.
        if counts.get("strip") and "team_immunity" in answers and "strip_react" not in answers:
            value -= 5 if counts.get("lockout") else 2
        if counts.get("atb_cap") and "team_atb" in answers:
            value -= 7
        return value

    def pick_order(self, available, own, account=None, opponents=(), picks_left=1):
        opponent_ids=frozenset(map(str,opponents))
        candidates=(tuple(i for i in available if i not in opponent_ids)
                    if account=='account2' else tuple(available))
        self.reply_table()    # design 34 §7.12-1: a table rebuilt by the learning cycle clears stale cached rankings
        ranked=list(self._rank_picks(candidates, tuple(own), account,
                                    tuple(sorted(opponent_ids)), picks_left))
        if not own and not opponent_ids and any(self.replay_first_pick(i) for i in ranked):
            # Design 33 stage 4: the true opener (nothing visible yet) follows top players' first picks.
            ranked=self.opener_order(ranked, account)
        core=[i for i in self.FIXED_CORE.get(account,()) if i in ranked]
        if not own and not opponent_ids:
            # 2026-11-29 (옥절 니키 first pick every match, 1-2 that night): the opener is seen before any opponent
            # pick, so the core shown first lets the opponent draft against it. The core is still secured, at our
            # next pick turn (picks are not exclusive: the opponent can not take it, only ban it later).
            core=[]
        return core+[i for i in ranked if i not in core]

    def own_weight(self, account):
        # 2026-11-29 (user: 옥절 승률·조합): 옥절's own 7-day results x3 (0.5 -> 1.5) so its real winners
        # (Leo 67%/42, 해강) outrank over-picked low performers (갑수, 우사); other accounts unchanged.
        # 2026-12-06 19:5x (user: "리플레이만 수천판 봤는데 좋은몹 판단도못하고"): at 1.5 own_record was +-6 next to
        # replay terms of 30-60, so 7-day results like 갑수 39% (53% without) barely moved a pick. Time-split check on
        # matches.csv: teams with the better earlier own record won 7-11 points more later. x3 changes 82/334 saved
        # picks (toward 슈타르크/우사/아벨리오). docs/okjeol/punisher3-goal-20261206.md 1-5.
        return 4.5 if account == 'account2' else self.OWN_WEIGHT

    def individual_terms(self, identity, own, account, opponents, counts=None, already=None, pressure=None):
        """Every individual pick term, by name. The ranking (_rank_picks) and the draft-reason log (explain) both
        sum these, so the logged score is the one the engine ranked with (2026-12-04 pick-plan 0단계: the log missed
        vs_extra/syn_extra/first_death and wrote own_record at 0.5 while 옥절 ranks with 1.5)."""
        own = tuple(own)
        counts = self.enemy_counts(opponents) if counts is None else counts
        already = {a for i in own for a in self.own[i].answers} if already is None else already
        pressure = self.PRESSURE.get(account, frozenset()) if pressure is None else pressure
        profile = self.own[identity]
        stats = self.stats_for(account)
        t = {'matchup': self.matchup_value(counts, profile.answers) * .30,
             'new_answers': self.matchup_value(counts, profile.answers - already) * .22,
             'meta_prior': self.meta_prior(identity),
             'pressure': 5 * (identity in pressure),
             'data_base': 100 * self.DATA_WEIGHT * (stats.base(identity) + stats.popularity(identity)),
             'data_vs_sum': sum(100 * self.DATA_WEIGHT * stats.vs(identity, e) for e in opponents),
             'data_synergy_sum': sum(100 * self.DATA_WEIGHT * stats.synergy(identity, o) for o in own)}
        # pick_delta may carry terms beyond base/popularity/vs/synergy; keep the ranking exact.
        t['data_other'] = (100 * self.DATA_WEIGHT * stats.pick_delta(identity, own, opponents, account)
                           - t['data_base'] - t['data_vs_sum'] - t['data_synergy_sum'])
        if opponents:
            # Design 33 stage 4: matchup against the visible opponents leads the pick.
            t['vs_extra'] = 100 * self.vs_extra() * sum(stats.vs(identity, e) for e in opponents)
            # Design 34 §7.12-1: top players' replies to these visible picks and how they did.
            t['reply'] = self.reply_value(identity, opponents)
        if own:
            # Design 34 D1 (12-02 capture): team score = matchup + 1.5 x duo synergy predicts winners best
            # (replays 0.591-0.594, 옥절 0.674-0.685 vs matchup alone 0.583 / 0.659).
            t['syn_extra'] = 100 * self.syn_extra() * sum(stats.synergy(identity, o) for o in own)
        if not opponents and hasattr(stats, 'opener_safety'):
            # 2026-11-25: with no enemy pick visible, weigh how the common picks counter it.
            t['opener_safety'] = 100 * self.DATA_WEIGHT * stats.opener_safety(identity)
        t['own_record'] = 100 * self.own_weight(account) * stats.own_delta(account, identity)
        if opponents and hasattr(stats, 'own_vs_delta'):
            # 2026-12-07 (user "응 넣어"): 옥절's own record of this monster against each visible opponent monster.
            t['own_vs'] = 100 * self.own_weight(account) * sum(stats.own_vs_delta(account, identity, e)
                                                                 for e in opponents)
        t['gap_fill'] = self.gap_fill(identity, own, opponents)
        t['heal_punish'] = self.heal_punish_penalty(identity, opponents)
        if account == 'account2':
            t['first_death'] = -self.first_death_penalty(identity)
        return t

    def individual(self, identity, own, account, opponents, counts=None, already=None, pressure=None):
        return sum(self.individual_terms(identity, own, account, opponents, counts, already, pressure).values())

    def _rank_picks(self, available, own, account, opponents, picks_left):
        own = tuple(i for i in own if i in self.own)
        available = tuple(i for i in available if i in self.own and i not in own)
        counts = self.enemy_counts(opponents)
        pressure = self.PRESSURE.get(account, frozenset())
        already = {answer for i in own for answer in self.own[i].answers}
        # A second answer survives one ban, but new answers are worth more.
        individual = {identity: self.individual(identity, own, account, opponents, counts, already, pressure)
                      for identity in available}

        @lru_cache(maxsize=None)
        def team_score(team):
            profiles = [self.own[i] for i in team]
            jobs = Counter(job for profile in profiles for job in profile.jobs)
            capabilities = {answer for profile in profiles for answer in profile.answers}
            capped = bool(counts.get("speed_cap") or "speed_cap" in capabilities)
            damage = sum(i in pressure or "damage" in self.own[i].jobs for i in team)
            value = 17 * bool(damage) + 8 * (damage >= 2)
            value += 12 * bool(jobs["support"]) + 5 * bool(jobs["tank"]) + 9 * bool(jobs["utility"])
            value += 5 * ("team_cleanse" in capabilities) + 5 * ("team_protection" in capabilities)
            value += 4 * ("strip" in capabilities) + 4 * ("cooldown" in capabilities)
            value += .42 * self.matchup_value(counts, capabilities)
            if capped:
                value -= 13 * sum(p.speed_damage for p in profiles)
            elif any(p.speed_lead for p in profiles) and len(team) >= 3:
                # 2026-11-25: the lead matters for the final team; on a 1-2 monster team the
                # bonus made the speed leader (Vanessa) the opener in every first pick (11-24: 2/13).
                value += 8 if account == "account2" else 4
                value += 5 * bool(capabilities & {"strip", "team_atb"})
            if "atb_cap" in capabilities:
                value -= 5 * sum("team_atb" in p.answers for p in profiles)
            if counts.get("control_react") and not capabilities & {"oblivion", "seal"}:
                value -= 4 * sum("lockout" in p.threats and "damage" not in p.jobs for p in profiles)
            if self.PUNISHER_CORE.issubset(team):
                value += 4
            return value

        def draft_value(team):
            team = tuple(sorted(team))
            value = team_score(team)
            if len(team) >= 4:
                # The opponent can remove one unit. Prefer an intact win
                # condition over stacking all answers on a single monster.
                value += .65 * min(team_score(team[:i] + team[i + 1:]) for i in range(len(team)))
            return value

        def rank(identity):
            team = (*own, identity)
            if picks_left == 2 and len(team) < 5:
                return individual[identity] + max(
                    (.7 * individual[partner] + draft_value((*team, partner))
                     for partner in available if partner != identity),
                    default=draft_value(team),
                )
            return individual[identity] + draft_value(team)

        return tuple(sorted(available, key=rank, reverse=True))

    # 2026-11-27 20:50 (옥절 30th, 렉시 one-shot 랙돌): an opponent whose kit punishes our healing (every heal gives it
    # gauge, five heals -> a DEF-ignoring hit) makes each of our healers feed it. Healer candidates lose points per such
    # opponent (at most two counted).
    HEAL_PUNISH_PICK = 6.0

    def healer(self, identity):
        cache = self.__dict__.setdefault('_healers', {})
        if identity not in cache:
            monster = self.monsters.get(str(identity)) or {}
            skills = getattr(self, '_skills', None) or {}
            cache[identity] = any('heal' in (skills.get(str(s)) or {}).get('roles', ())
                                  and not (skills.get(str(s)) or {}).get('passive')
                                  for s in monster.get('skill_ids', ()))
        return cache[identity]

    def heal_punish_penalty(self, identity, opponents):
        if not opponents or not self.healer(identity):
            return 0.0
        try:
            from rta_local.threat import heal_punisher
            n = sum(1 for o in set(map(str, opponents)) if heal_punisher(o))
        except Exception:
            return 0.0
        return -self.HEAL_PUNISH_PICK * min(n, 2)

    def gap_fill(self, identity, own, opponents):
        """Design 28: enemy pressure this pick newly answers (coverage after - before)."""
        if not opponents or identity not in self.own:
            return 0.0
        before = self.coverage(opponents, own)
        after = self.coverage(opponents, (*own, identity))
        return self.GAP_FILL_SCALE * sum(v['pressure'] * (after[k]['coverage'] - v['coverage'])
                                         for k, v in before.items())

    def explain(self, candidates, own, account=None, opponents=()):
        """Why each pick candidate scores (user 2026-11-26: "대응근거는 항상 기록에 남기도록").
        Same individual terms as _rank_picks; the team term (draft_value) is reflected in the rank."""
        own = tuple(i for i in own if i in self.own)
        counts = self.enemy_counts(opponents)
        already = {answer for i in own for answer in self.own[i].answers}
        stats = self.stats_for(account)
        rows = []
        for identity in candidates:
            if identity not in self.own:
                continue
            profile = self.own[identity]
            terms = self.individual_terms(identity, own, account, opponents, counts, already)
            row = {'id': identity,
                   'answers_enemy_threats': sorted(k for k, v in responses(counts, profile.answers).items() if v),
                   'data_vs': {str(e): round(100 * self.DATA_WEIGHT * stats.vs(identity, e), 2) for e in opponents},
                   'data_synergy': {str(o): round(100 * self.DATA_WEIGHT * stats.synergy(identity, o), 2) for o in own}}
            # Scalar terms exactly as ranked (data_vs/data_synergy sums are shown per opponent/partner above).
            row.update({k: round(v, 2) for k, v in terms.items()
                        if k not in ('data_vs_sum', 'data_synergy_sum')})
            if opponents:
                before = self.coverage(opponents, own)
                after = self.coverage(opponents, (*own, identity))
                row['covers_gaps'] = sorted(k for k, v in before.items()
                                            if v['coverage'] < .5 and after[k]['coverage'] > v['coverage'])
                row.setdefault('reply', 0.0)
                pairs = self.reply_pairs(identity, opponents)
                if pairs:
                    row['reply_games'] = {e: list(v) for e, v in pairs.items()}
            # 'individual' = the exact value _rank_picks adds before the team term (draft_value).
            row['individual'] = round(sum(terms.values()), 2)
            rows.append(row)
        return rows

    def explain_ban(self, opponent, identities, own=(), account=None):
        """Threat terms per opponent slot behind ban()."""
        known = {slot: str(identities.get(slot, slot)) for slot in opponent
                 if str(identities.get(slot, slot)) in self.enemy}
        own_profiles = [self.own[i] for i in own if i in self.own]
        capabilities = {answer for profile in own_profiles for answer in profile.answers}
        out = []
        cov = self.coverage(list(known.values()), own)
        counts = self.enemy_counts(known.values())
        for slot, identity in known.items():
            profile = self.enemy[identity]
            counters = responses(profile.threats, capabilities)
            uncovered = {k: round(self.COVERAGE_SCALE * self.THREAT_WEIGHT.get(k, 4) * self.category_mult(k)
                                  * (1 - cov.get(k, {}).get('coverage', 0)) * (1 if counts[k] == 1 else .60), 1)
                         for k in profile.threats}
            out.append({'slot': slot, 'id': identity, 'threats': sorted(profile.threats),
                        'countered_by_us': sorted(k for k in profile.threats if counters[k]),
                        'uncovered': {k: v for k, v in sorted(uncovered.items(), key=lambda kv: -kv[1]) if v > 0},
                        'coverage_value': round(sum(uncovered.values()), 1),
                        'data_threat': round(100 * self.DATA_WEIGHT * self.stats_for(account).threat(identity, own), 2),
                        'meta_prior': round(self.meta_prior(identity), 2),
                        'replay_ban': round(self.replay_ban_pref(identity), 2),
                        'own_ban': round(self.own_ban_value(identity, account), 2)})
        return {'known': len(known), 'min_known': self.BAN_MIN_KNOWN, 'slots': out, 'team': cov}

    def ban(self, opponent, identities, own=(), account=None):
        known = {slot: str(identities.get(slot, slot)) for slot in opponent
                 if str(identities.get(slot, slot)) in self.enemy}
        # 2026-11-09 (312 matches): choosing among only 1-2 recognized monsters
        # won 26-27% when picking second; banning slot 0 won 50-67%.
        if len(known) < self.BAN_MIN_KNOWN:
            return opponent[0]
        scores = self.ban_scores(opponent, identities, own, account)
        return max(scores, key=scores.get)

    def ban_scores(self, opponent, identities, own=(), account=None):
        """Ban value per recognized opponent slot (2026-12-04 split out of ban() for offline replays)."""
        known = {slot: str(identities.get(slot, slot)) for slot in opponent
                 if str(identities.get(slot, slot)) in self.enemy}
        own_profiles = [self.own[i] for i in own if i in self.own]
        counts = self.enemy_counts(known.values())
        capabilities = {answer for profile in own_profiles for answer in profile.answers}

        cov = self.coverage(list(known.values()), own)

        def threat(slot):
            identity = known[slot]
            profile = self.enemy[identity]
            # Design 28: what banning this monster removes from the threats WE cannot answer.
            value = self.COVERAGE_SCALE * sum(
                self.THREAT_WEIGHT.get(kind, 4) * self.category_mult(kind)
                * (1 - cov.get(kind, {}).get('coverage', 0)) * (1 if counts[kind] == 1 else .60)
                for kind in profile.threats)
            try:
                from rta_local.match_review import threat_adj
                value += threat_adj(identity)
            except Exception:
                pass
            if "speed_cap" in profile.threats:
                value += 22 * sum(p.speed_damage for p in own_profiles)
                value += 7 * any(p.speed_lead for p in own_profiles)
            if "atb_cap" in profile.threats:
                value += 9 * sum("team_atb" in p.answers for p in own_profiles)
            if "control_react" in profile.threats and not capabilities & {"oblivion", "seal"}:
                value += 6 * sum("lockout" in p.threats for p in own_profiles)
            value += 100 * self.DATA_WEIGHT * self.stats_for(account).threat(identity, own)
            # Design 33 stage 4 (2026-12-01): ban the monster that lowers our matchup margin most. 옥절 bans that did
            # won 44/79 (56%), other bans 19/44 (43%).
            value -= 100 * self.vs_extra() * sum(self.stats_for(account).vs(o, identity) for o in own)
            value += self.replay_ban_pref(identity)
            value += self.own_ban_value(identity, account)
            return value + self.meta_prior(identity)

        return {slot: threat(slot) for slot in known}

    # User order per account; the first one on the field and eligible leads.
    LEADER_ORDER = {
        # 2026-11-11 (2nd): 불발 (Vanessa, 33% attack speed) → Celia (48% accuracy, arena)
        # → 물선인 (Woosa, 41% accuracy) → data choice.
        'account3': ('13812', '21414', '18611'),
    }

    def leader(self, remaining, identities, eligible, account=None):
        for wanted in self.LEADER_ORDER.get(account, ()):
            slot = next((u for u in remaining if str(identities.get(u, u)) == wanted and u in eligible), None)
            if slot is not None:
                return slot
        # 2026-11-20 user rule (all modes): speed lead > HP lead > any arena lead.
        # Our own speed cap (Leo) still makes a speed lead worthless.
        from swmanager.skill_catalog import best_leader
        # 2026-12-04 00:1x (user: "공속 33 리더가 있는데", 옥절 12-04 첫 판 바네사+Leo → 조세핀 적중 리더): Leo's passive
        # limits every speed to LEO'S speed, which our speed lead raises too, so the lead is not worthless. Top-player
        # replays with Leo and a speed leader fielded: speed lead 18 / 38 (defense 12, HP 7). The 11-20 user order
        # (speed > HP > arena lead) now holds with Leo as well.
        ranked = best_leader(self.monsters, [u for u in remaining if u in eligible] or list(remaining), identities,
                             speed_capped=False)
        if ranked is not None:
            return ranked
        units = [str(identities.get(slot, slot)) for slot in remaining]
        choices = [unit for unit in remaining if unit in eligible]
        observed = {unit: self.stats_for(account).lead_rate(str(identities.get(unit, unit))) for unit in choices}
        if any(rate is not None for rate in observed.values()):
            # How often Guardian players lead with this monster when they field
            # it, discounted for element leads that cover few of our units, plus
            # our own result with it as leader (2026-11-09: Gapsoo lead 10/31).
            def data_value(slot):
                unit = str(identities.get(slot, slot))
                leader = self.monsters.get(unit, {}).get("leader_skill") or {}
                rate = observed.get(slot) or 0.0
                if leader.get("area") == "Element":
                    covered = sum(self.monsters.get(i, {}).get("element") == leader.get("element") for i in units)
                    rate *= 1 if covered >= 3 else .5
                return rate + 2 * self.stats_for(account).own_leader_delta(account, unit)
            return max(choices, key=data_value, default=None)

        def value(slot):
            unit = str(identities.get(slot, slot))
            leader = self.monsters.get(unit, {}).get("leader_skill") or {}
            attr = leader.get("attribute")
            area = leader.get("area")
            affected = (sum(self.monsters.get(i, {}).get("element") == leader.get("element") for i in units)
                        if area == "Element" else len(units))
            team_value = leader.get("amount", 0) * affected
            return (int(attr == "Attack Speed" and area in {"Arena", "General"}), team_value)

        return max((unit for unit in remaining if unit in eligible), key=value, default=None)


class LocalController(Controller):
    def pick_hold(self):
        """Favorites the account profile keeps out of picks: `pick_hold` {id: reason} in profiles/rta-local-<account>.json.

        2026-12-04 16:1x (user: "즐겨찾기목록에서 뺄거 빼고 더할거 더해요 … 룬이없는것들은 내가 퇴근하고 채워줄테니",
        docs/okjeol/pick-plan-20261204.md): monsters added to the World Arena favorites before their arena runes are
        set stay recognised in the pick pool but are never picked. Re-read when the file changes (no restart needed
        to release a monster); an unreadable file keeps the last good value."""
        path=getattr(self,'pick_hold_path',None) or Path(__file__).resolve().parents[1]/'profiles'/('rta-local-%s.json'%self.account)
        cache=getattr(self,'_pick_hold_cache',None)
        try:mtime=Path(path).stat().st_mtime
        except OSError:return cache[1] if cache else frozenset()
        if cache and cache[0]==mtime:return cache[1]
        try:
            hold=frozenset(str(k) for k in (json.loads(Path(path).read_text(encoding='utf-8')).get('pick_hold') or {}))
        except Exception:
            logging.getLogger('swmanager').exception('%s pick_hold read failed',self.account)
            return cache[1] if cache else frozenset()
        if cache is None or cache[1]!=hold:
            logging.getLogger('swmanager').info('%s pick_hold %s',self.account,sorted(hold))
        self._pick_hold_cache=(mtime,hold)
        return hold

    def draft_round_elapsed(self,frame,now):
        """Seconds since the first verified frame of this pick turn (match, stage_id), or None."""
        key='%s|%s'%(frame.get('match_id'),frame.get('stage_id'))
        if not frame.get('match_id') or not frame.get('stage_id') or not isinstance(now,(int,float)):return None
        seen=self.data.get('draft_round_since') or {}
        if seen.get('key')!=key:
            seen={'key':key,'since':now};self.data['draft_round_since']=seen
        return max(0.0,now-seen['since'])

    def pool_settling(self,frame,now):
        """True while the page reached by our last swipe (this pick turn) is still mostly unread."""
        sent=getattr(self,'_draft_pool_sent',None)
        if (not sent or sent[0]!=(frame.get('match_id'),frame.get('stage_id'))
                or not isinstance(now,(int,float)) or not 0<=now-sent[1]<POOL_SETTLE_WAIT):return False
        unknown=sum(1 for i in (frame.get('pool_page_ids') or ()) if i is None)
        return unknown>POOL_SETTLE_UNKNOWN

    def seek_draft_candidate(self,frame,wanted,now=None):
        """At most one gesture in either direction for this verified choice."""
        if (self.account!='account2' or frame.get('pool_verified') is not True
                or not frame.get('pool_page_key') or frame.get('confirm_enabled') is not False):return None
        gestures=frame.get('pool_gestures') or {}
        key=(frame.get('match_id'),frame.get('stage_id'),wanted)
        if getattr(self,'_draft_pool_scope',None)!=key[:2]:
            self._draft_pool_scope=key[:2]
            self._draft_pool_searches={}
            self._draft_pool_moves=0
        state=self._draft_pool_searches.setdefault(wanted,
            {'key':key,'used':set(),'token':None,'direction':None})
        observed=self.data.get('pool_navigation_observation') or {}
        if (state['token'] and observed.get('token')==state['token']
                and observed.get('account')==self.account
                and observed.get('match_id')==key[0] and observed.get('stage_id')==key[1]):
            # Unchanged means no movement was observed, not proof of an edge.
            # Either outcome consumes this direction: never blindly re-drag.
            state['used'].add(state['direction'])
            self._draft_pool_moves+=1
            state['token']=None
        if self._draft_pool_moves>=4:return None
        direction=next((d for d in ('right','left') if d not in state['used'] and d in gestures),None)
        if direction is None:
            if state['used']>={'right','left'}:
                # Both pages looked at and it never showed (unreadable tile, not in the game pool): remember for this
                # match so the early seek (DRAFT_SEEK_BUDGET) does not spend every pick turn on it.
                miss=self.data.get('draft_pool_missing') or {}
                if miss.get('match')!=key[0]:miss={'match':key[0],'ids':[]}
                if wanted not in miss['ids']:
                    miss['ids'].append(wanted)
                    logging.getLogger('swmanager').info('%s draft seek: %s not found on either page this match',
                                                        self.account,wanted)
                self.data['draft_pool_missing']=miss
            return None
        token=str(key[0])+':'+str(key[1])+':pool:'+wanted+':'+direction+':'+frame['pool_page_key']
        if token in self.data.get('acked',[]):
            state['used'].add(direction)
            return None
        state.update(token=token,direction=direction)
        if isinstance(now,(int,float)):self._draft_pool_sent=(key[:2],now)
        return direction,token

    def log_final_team(self,frame,remaining,identities,leader):
        """2026-11-30 17:25 (user: 옥절 드래프트 기록에 상대가 밴한 우리 몬스터): once per match at the leader stage, the
        final four, the monster the opponent banned from us and our leader go to draft-reasons ('leader' record), so
        draft analysis (tools/claude/replay_draft_winner.py, design 28) uses the real final team, not our five picks."""
        match=frame.get('match_id')
        banned=list(frame.get('banned_own') or [])
        if not match or len(remaining)!=4 or len(banned)!=1 or getattr(self,'_final_team_logged',None)==match:
            return
        self._final_team_logged=match
        ids=lambda xs:[str(identities.get(x,x)) for x in xs]
        write_draft_reason(self.account,{'kind':'leader','match_id':match,'final_own':ids(remaining),
            'banned_by_opponent':ids(banned)[0],'leader':ids([leader])[0] if leader else None})

    def prepare_policy(self):
        """Warm immutable catalog data before the live capture/input loop."""
        if getattr(self,'policy_prepared',False):return
        if not hasattr(self,'draft_policy'):self.draft_policy=DraftPolicy(self.planner)
        target_traits()
        self.policy_prepared=True

    def on_action_dispatched(self,action,frame):
        if (action.kind=='pick' and frame.get('account')==self.account
                and frame.get('verified') is True and frame.get('match_id')):
            intent=getattr(self,'_draft_pick_intent',{})
            if intent.get('match_id')==frame['match_id']:
                core=self.draft_policy.FIXED_CORE.get(self.account,())
                reason='고정 코어 확보' if action.value in core else '상대 조합 대응·코어 대체'
                self.data['draft_pick_last']={**intent,'picked':action.value,'reason':reason}
                logging.getLogger('swmanager').info('%s draft policy pick=%s reason=%s opponents=%s unavailable_core=%s',
                    self.account,action.value,reason,intent.get('opponents'),intent.get('unavailable_core'))
                preferred=intent.get('preferred') or []
                write_draft_reason(self.account,{'kind':'pick','match_id':frame['match_id'],'picked':action.value,
                    'rank':preferred.index(action.value)+1 if action.value in preferred else None,
                    'preferred':preferred,'own':intent.get('own'),'opponents':intent.get('opponents'),
                    'reason':reason,'candidates':intent.get('explain'),
                    # 2026-12-04 pick-plan 0단계: what was on screen and why a seek ran (K1 diagnosis)
                    'visible':intent.get('visible'),'wanted_visible':intent.get('wanted_visible'),
                    'seek_reason':intent.get('seek_reason'),'round_elapsed':intent.get('round_elapsed')})
        if (action.kind!='target' or frame.get('account')!=self.account
                or frame.get('verified') is not True or not frame.get('match_id')):return
        enemy=next((u for u in frame.get('enemies',()) if u.get('id')==action.value),None)
        if enemy is None:return # Ally care never moves damage focus.
        old=self.data.get('focus_fire') or {}
        self.data['focus_fire']={'account':self.account,'match_id':frame['match_id'],
                                 'target_uid':enemy.get('uid'),'target_hp':enemy.get('hp')}
        if old.get('match_id')==frame['match_id']:   # heal-rebound memory lives for the whole match
            for k in ('hp_low','hp_low_n','rebounds','progress'):
                if k in old:self.data['focus_fire'][k]=old[k]
            # the challenger count survives repeated hits on the same focus; a new focus starts over
            if old.get('switch') and old.get('target_uid')==enemy.get('uid'):
                self.data['focus_fire']['switch']=old['switch']
        if note_focus_progress(self.data['focus_fire'],enemy.get('uid'),enemy.get('hp'),getattr(action,'token',None)):
            p=self.data['focus_fire']['progress'][enemy.get('uid')]
            logging.getLogger('swmanager').info('%s focus stalled: %s hit %d turns, hp %.2f -> %.2f; moved behind other targets',
                                                self.account,enemy.get('uid'),p['n'],p['start'],enemy.get('hp'))

    def hold_skills_when_all_protected(self,frame):
        """2026-12-02 19:15 다에 caeb7632 T10-T17: every enemy was invincible at once and the bot spent cooldown damage
        skills (갑수 S2 …) on 0-damage hits 7 times. While every living enemy is invincible/defending, keep only skill 1
        and non-damage skills (heal, buff, cleanse, shield, revive, ally attack bar): the big skills wait."""
        try:
            enemies=[u for u in frame.get('enemies',()) if (u.get('hp') if isinstance(u.get('hp'),(int,float)) else 1)>.005]
            if not enemies or not all(_names(u.get('buffs'))&{'invincible','invincibility','defend'} for u in enemies):
                return frame
            ready=frame.get('ready_skills') or {}
            keep={}
            for sid,ok in ready.items():
                sk=self.planner.skills.get(str(sid),{})
                keep[sid]=ok if (ok is True and (sk.get('slot')==1 or not sk.get('damage'))) else (False if ok is True else ok)
            if not any(v is True for v in keep.values()) or keep==ready:
                return frame
            note='%s|%s'%(frame.get('match_id'),frame.get('stage_id'))
            if self.data.get('all_protected_note')!=note:
                self.data['all_protected_note']=note
                logging.getLogger('swmanager').info('%s every enemy invincible/defending: big damage skills held (%s)',
                                                    self.account,sorted(str(k) for k,v in keep.items() if v is True))
            return {**frame,'ready_skills':keep}
        except Exception:
            logging.getLogger('swmanager').exception('%s all-protected hold failed',self.account)
            return frame

    # 2026-12-07 11:1x (user: "풍유니도 픽해놓고 인간폼 2스쓰는게 포인트인데 쉴드걸고있네"): 다이아나 (Wind Unicorn) is
    # picked for the human form's skill 2 (Inevitable Wound: attack + strip + debuff). 옥절 04ecf042: T2 beast form used
    # skill 2 (shield) with the transform ready (replay policy), T5 used skill 1 with the transform ready (the engine
    # chose the transform, the fresh frame's '행동 제어' score took skill 1), T14 the human form switched back to the
    # beast with its skill 2 on cooldown. Rule, every account: beast form -> the transform whenever it is ready (free,
    # instant extra turn); human form -> never switch back (skill 1 while skill 2 cools down).
    # 2026-12-13 (user, 다에: "풍유니는 인간폼해서 2스쓰고 게이지나 폭주가터지면 다시 동물폼으로가서 평타치고 2스쿨돌면
    # 인간형으로가서 스킬쓰고 반복이야"): the 12-07 rule kept the human form on skill 1 while skill 2 cooled down. Now,
    # every account: human form -> skill 2 when ready, otherwise switch back to the beast (free, instant turn);
    # beast form -> skill 1 (no shield, no transform) until the human skill 2 has cooled down, then the transform.
    # The human skill 2 is not on the beast's panel: count Diana's own turns (distinct turn frames) since it was used.
    DIANA_BEAST,DIANA_HUMAN='21513','21613'
    DIANA={'beast_basic':1702,'to_human':1677,'human_s2':1687,'human_basic':1682,'to_beast':1697}
    DIANA_S2_TURNS=2  # skill 2 (max-skilled cooldown 3) used on Diana turn t -> transform on turn t+2, skill 2 on t+3

    def _diana_track(self,frame):
        match=str(frame.get('match_id'));stage=str(frame.get('stage_id'))
        book=self.data.setdefault('diana_s2',{})
        if book.get('match')!=match:book.clear();book.update(match=match,used=None,turns=[])
        if stage not in book['turns'] and book.get('used')!=stage:book['turns'].append(stage)
        return book

    def _diana_only(self,frame,sid):
        ready=frame.get('ready_skills') or {}
        if not any(str(k)==str(sid) and v is True for k,v in ready.items()):return None
        trial={**frame,'ready_skills':{k:(v if str(k)==str(sid) else (False if v is True else v)) for k,v in ready.items()},
               'valid_skill_targets':None}  # the panel's arrow mask belongs to the previously selected skill
        from swmanager.world_arena import catalog_decision
        if catalog_decision(self.planner,trial,record=False) is None:return None
        return trial

    def apply_form_rules(self,frame):
        try:
            actor=str(frame.get('actor_com2us_id'))
            if actor not in (self.DIANA_BEAST,self.DIANA_HUMAN) or not frame.get('ready_skills'):return frame
            book=self._diana_track(frame)
            stage=str(frame.get('stage_id'))
            ready=frame['ready_skills']
            def is_ready(sid):return any(str(k)==str(sid) and v is True for k,v in ready.items())
            since=len([t for t in book['turns'] if t!=stage]) if book.get('used') else None
            if actor==self.DIANA_HUMAN:
                if is_ready(self.DIANA['human_s2']):
                    trial=self._diana_only(frame,self.DIANA['human_s2']);why='skill 2'
                    if trial is not None:book.update(used=stage,turns=[])
                else:
                    if since is None or since>=self.DIANA_S2_TURNS:book.update(used=stage,turns=[])  # seen cooling down: count again from here
                    trial=self._diana_only(frame,self.DIANA['to_beast']);why='back to beast (skill 2 cooling down)'
            else:
                s2_ready=since is None or since>=self.DIANA_S2_TURNS
                if s2_ready:
                    trial=self._diana_only(frame,self.DIANA['to_human']);why='transform (human skill 2 ready)'
                else:
                    trial=self._diana_only(frame,self.DIANA['beast_basic']);why='basic (human skill 2 cooling down %s/%s)'%(since,self.DIANA_S2_TURNS)
            if trial is None:return frame
            note='%s|%s'%(frame.get('match_id'),stage)
            if self.data.get('form_rule_note')!=note:
                self.data['form_rule_note']=note
                logging.getLogger('swmanager').info('%s form rule %s: %s',self.account,actor,why)
            return trial
        except Exception:
            logging.getLogger('swmanager').exception('%s form rule failed',self.account)
            return frame

    def steer_skill_from_replays(self,frame):
        """Design 34 B2 (2026-12-02, user: 각 몬스터가 어떤 스킬을 쓸지 예측해서 맞추도록 학습): keep only the skill top
        players use in this ready state (held-out replays 57% vs SkillPlanner 47%). Unchanged frame when the policy has
        no data, the learned skill is not ready, or the engine cannot use it now (targets, bombs, protection)."""
        from rta_local.weights import w as _w
        if not _w('battle.replay_skill_policy',True):return frame
        try:
            from rta_local.replay_policy import skill_slot
            from swmanager.world_arena import catalog_decision
            actor=frame.get('actor_com2us_id')
            ready=frame.get('ready_skills') or {}
            by_slot={}
            for sid,ok in ready.items():
                sk=self.planner.skills.get(str(sid),{})
                if ok is True and not sk.get('passive') and sk.get('slot') in (1,2,3,4):
                    by_slot[str(sk['slot'])]=sid
            # 2026-12-10 (user: 물음양 3번 먼저, 풍토템 4번): a user-forced slot (skill_catalog.FORCED_SLOT) that is ready
            # wins over the learned replay choice.
            from swmanager.skill_catalog import FORCED_SLOT
            if str(FORCED_SLOT.get(str(actor))) in by_slot:return frame
            want=skill_slot(actor,list(by_slot)) if actor is not None else None
            note='%s|%s'%(frame.get('match_id'),frame.get('stage_id'))
            first=self.data.get('replay_skill_note')!=note
            if first:
                self.data['replay_skill_note']=note
            use=frame
            # 2026-12-02 18:30 (다에 3승 8패): the policy plays the MOST COMMON choice. Top players use 갑수's skill 2 in about
            # a third of (1,2)-ready turns, so 'most common' was always skill 1 and 다에 used skill 1 on 130 of 149 turns
            # with a bigger skill ready (희옥 25/99). Older replays also counted turns as '2 ready' when it was not
            # (guessed cooldowns), inflating skill 1. The policy may still choose between the bigger skills, but never
            # forces skill 1 over the engine's choice.
            if want is not None and str(want)=='1':
                want=None
            if want is not None and want in by_slot and len(by_slot)>=2:
                only={k:(v if str(k)==str(by_slot[want]) else False) for k,v in ready.items()}
                trial={**frame,'ready_skills':only}
                if catalog_decision(self.planner,trial,record=False) is not None:
                    use=trial
                    if first:
                        logging.getLogger('swmanager').info('%s replay skill policy: %s ready %s -> slot %s',
                                                            self.account,actor,sorted(by_slot),want)
            if first:
                # Design 34 §7 step 4: dense per-turn log of our own matches (engine choice vs learned vs used).
                try:
                    eng=catalog_decision(self.planner,frame,record=False)
                    got=catalog_decision(self.planner,use,record=False) if use is not frame else eng
                    slot=lambda d:(self.planner.skills.get(str(d.skill_id),{}).get('slot') if d else None)
                    import json as _json,time as _time
                    from pathlib import Path as _P
                    path=_P(__file__).resolve().parents[1]/'data-runtime'/'ml'/'live-turns.jsonl'
                    path.parent.mkdir(parents=True,exist_ok=True)
                    row={'at':round(_time.time(),2),'account':self.account,'match':frame.get('match_id'),
                         'turn':frame.get('stage_id'),'actor':actor,'ready':sorted(by_slot),'learned':want,
                         'engine':slot(eng),'used':slot(got),
                         'enemies':[[u.get('uid') or u.get('id'),u.get('hp')] for u in frame.get('enemies',())],
                         'allies':[[u.get('id'),u.get('hp')] for u in frame.get('allies',())]}
                    with open(path,'a',encoding='utf-8') as fh:
                        fh.write(_json.dumps(row,ensure_ascii=False,default=str)+chr(10))
                except Exception:
                    logging.getLogger('swmanager').exception('%s live turn log failed',self.account)
            return use
        except Exception:
            logging.getLogger('swmanager').exception('%s replay skill policy failed',self.account)
            return frame

    TEAM_SIZE=4   # 5 picks - 1 ban

    def revive_dead_allies(self,frame):
        """2026-12-04 01:0x (user: "불발 3번 부활스킬도 안 쓰잖아 지금", 옥절 925c8cad T19/24/29/34): a dead ally has no HP
        bar, so the frame never lists it and the planner's revive rule ('쓰러진 아군이 있고 부활 가능한 경우') never
        matched; 바네사 hit with skill 1 four times while an ally lay dead. (Her skill 3 fires by itself only when it is
        ready at the moment of death, so a dead ally + ready skill 3 means it must be cast by hand.)
        - choosing: fewer living allies than this match's peak (max 4) now and on our previous own turn, and a ready revive
          skill -> that skill only, with a dead placeholder ally so the planner selects it;
        - aiming: once the revive skill is selected, the game draws arrows only over dead allies -> those are dead."""
        try:
            actor=frame.get('actor_com2us_id');ready=frame.get('ready_skills') or {}
            revive=[sid for sid,ok in ready.items() if ok is True
                    and 'revive' in (self.planner.skills.get(str(sid),{}).get('roles') or ())
                    and not self.planner.skills.get(str(sid),{}).get('passive')]
            match=frame.get('match_id');turn=frame.get('stage_id')
            token='%s:%s'%(match,turn)
            selection=self.data.get('selection') or {}
            if (selection.get('token')==token and 'revive' in (self.planner.skills.get(str(selection.get('skill_id')),{}).get('roles') or ())):
                allies=[{**u,'alive':False,'hp':0.0} for u in frame.get('allies',())]
                return {**frame,'allies':allies} if allies else frame
            if selection.get('token')==token:return frame
            living=len([u for u in frame.get('allies',()) if u.get('alive',True)])
            peaks=self.data.setdefault('ally_peak',{})
            if match not in peaks and len(peaks)>8:peaks.clear()
            peak=peaks[match]=min(self.TEAM_SIZE,max(peaks.get(match,0),living))
            # A missed HP bar also looks like a dead ally (27 % of one-turn shortfalls in live-turns.jsonl rose again
            # later); the shortfall must also have been seen on our previous own turn (12 %). A wrong cast draws no
            # ally arrow and the runtime falls back to a basic attack.
            last=self.data.setdefault('ally_last',{})
            if match not in last and len(last)>8:last.clear()
            prev=last.get(match)
            if not prev or prev[0]!=turn:
                last[match]=(turn,living,prev[1] if prev else None)
            before=last[match][2]
            # 2026-12-11 11:50 (user: "불발 3스는 아군이 죽은애가없으면 못쓴단말야 … 아군죽은애도없는데 3스를 쓰려고하네",
            # 희옥 479a75f4 T8): half of our own turns read 3 of 4 ally bars, so the two-turn rule still fired with all
            # four alive. 바네사's skill 3 revives by itself when it is ready at the moment an ally dies, so a dead ally
            # next to a ready skill 3 exists only if that death fell in a cooldown. An auto-revive skill is 'armed' when
            # one of the caster's own turns saw it on cooldown, and disarmed on a caster turn with it ready and the team full.
            armed=self.data.setdefault('revive_armed',{})
            if len(armed)>64:armed.clear()
            for sid0 in self.auto_revive_skills(actor):
                key='%s|%s|%s'%(match,actor,sid0)
                if ready.get(sid0,ready.get(str(sid0))) is not True:armed[key]=True
                elif living>=peak:armed[key]=False
            blocked=[sid0 for sid0 in revive if str(sid0) in {str(x) for x in self.auto_revive_skills(actor)}
                     and not armed.get('%s|%s|%s'%(match,actor,sid0))]
            if blocked and living<peak and before is not None and before<peak:
                note='%s|%s'%(match,turn)
                if self.data.get('revive_note')!=note:
                    self.data['revive_note']=note
                    logging.getLogger('swmanager').info('%s revive skipped: %s skill %s never on cooldown since the team was '
                                                        'full (it revives by itself); %d of %d bars read',
                                                        self.account,actor,blocked[0],living,peak)
            revive=[sid0 for sid0 in revive if sid0 not in blocked]
            if not revive or living>=peak or living==0 or before is None or before>=peak:
                return frame
            sid=revive[0]
            from swmanager.world_arena import catalog_decision
            dead=[{'id':'ally:dead:%d'%i,'hp':0.0,'alive':False,'selectable':True,'affinity':'unknown'} for i in range(peak-living)]
            trial={**frame,'ready_skills':{k:(v if str(k)==str(sid) else False) for k,v in ready.items()},
                   'allies':list(frame.get('allies',()))+dead}
            if catalog_decision(self.planner,trial,record=False) is None:return frame
            self._revive_origin=(token,frame)   # the turn's frame with enemies, for a refused revive (revive_refused)
            note='%s|%s'%(match,turn)
            if self.data.get('revive_note')!=note:
                self.data['revive_note']=note
                logging.getLogger('swmanager').info('%s revive: %s living allies %d of %d -> skill %s',
                                                    self.account,actor,living,peak,sid)
            return trial
        except Exception:
            logging.getLogger('swmanager').exception('%s revive rule failed',self.account)
            return frame

    def auto_revive_skills(self,actor):
        """Revive skills of this monster that also fire by themselves when an ally takes lethal damage while they are
        ready (바네사 'Warrior's Return': "activated instantly when another ally takes damage that causes death")."""
        out=[]
        for sid in (self.planner.monsters.get(str(actor),{}).get('active_skill_ids') or ()):
            sk=self.planner.skills.get(str(sid),{})
            text=str(sk.get('description') or '').lower()
            if 'revive' in (sk.get('roles') or ()) and 'causes death' in text and 'activated' in text:out.append(sid)
        return out

    REVIVE_ARROW_WAIT=.6

    def revive_refused(self,frame,now):
        """2026-12-11 11:50 희옥 479a75f4 T8: skill 3 (revive) was selected with no dead ally; the game drew no ally
        arrow, the frame then had no enemies either (enemy arrows belong to skill 1), so the basic-attack fallback had
        nothing to aim at and the turn ran out (no_usable_action). No ally arrow for 0.6 s after the revive skill shows
        selected = nobody to revive: select skill 1; its own arrows aim the next frame."""
        if self.data.get('pending_action'):return None
        if not isinstance(frame.get('captured_at'),(int,float)) or not 0<=now-frame['captured_at']<=self.MAX_FRAME_AGE:return None
        match=frame.get('match_id');token='%s:%s'%(match,frame.get('stage_id'))
        selection=self.data.get('selection') or {}
        sid=selection.get('skill_id')
        if selection.get('token')!=token or sid is None:return None
        skill=self.planner.skills.get(str(sid),{})
        if 'revive' not in (skill.get('roles') or ()) or frame.get('selected_skill')!=skill.get('slot'):return None
        masks=frame.get('valid_skill_targets') or {}
        arrows=masks.get(sid,masks.get(str(sid)))
        probe=self.data.get('revive_probe') or {}
        if arrows is None or arrows:
            if probe.get('token')==token:self.data['revive_probe']=None
            return None
        if probe.get('token')!=token:
            self.data['revive_probe']={'token':token,'since':frame['captured_at']};return None
        if frame['captured_at']-probe['since']<self.REVIVE_ARROW_WAIT:return None
        actor=frame.get('actor_com2us_id');ready=frame.get('ready_skills') or {}
        basic=next((b for b in self.planner.monsters.get(str(actor),{}).get('active_skill_ids',())
                    if self.planner.skills.get(str(b),{}).get('slot')==1
                    and ready.get(b,ready.get(str(b))) is True),None)
        # 2026-12-11 12:44 (user: "불발 123스 다 가능하면 3스 우리팀 죽은애 없으면 2스를써야지 왜 평타를쳐요", 희옥
        # 7bd78c50 T14): the refusal always fell back to skill 1. The turn's own choice without the revive skill is
        # made on this turn's frame from before the revive (it still had the enemies); skill 1 only if none.
        choice=(basic,1)
        origin=getattr(self,'_revive_origin',None)
        if origin and origin[0]==token:
            from swmanager.world_arena import catalog_decision
            base=origin[1]
            no_revive={k:(False if 'revive' in (self.planner.skills.get(str(k),{}).get('roles') or ()) else v)
                       for k,v in (base.get('ready_skills') or {}).items()}
            try:
                d=catalog_decision(self.planner,{**base,'ready_skills':no_revive,'valid_skill_targets':None},record=False)
            except Exception:
                d=None
            if d is not None and ready.get(d.skill_id,ready.get(str(d.skill_id))) is True:choice=(d.skill_id,d.slot)
        if choice[0] is None:return None
        basic,slot=choice
        self.data['revive_probe']=None
        for key in list((self.data.get('revive_armed') or {})):
            if key.startswith('%s|%s|'%(match,actor)):self.data['revive_armed'][key]=False
        last=self.data.get('ally_last') or {}
        if match in last:last[match]=(frame.get('stage_id'),last[match][1],None)
        logging.getLogger('swmanager').info('%s revive refused: no ally arrow after skill %s -> skill %s (%s)',
                                            self.account,sid,slot,basic)
        self.data['selection']={'token':token,'slot':slot,'skill_id':basic,'reason':'revive refused: nobody to revive'}
        self.data['acked']=[t for t in self.data.get('acked',()) if t!=token+':skill']
        return self.emit('skill',slot,token+':skill')

    def plan(self,frame,now):
        if not hasattr(self,'draft_policy'):self.draft_policy=DraftPolicy(self.planner)
        stage=frame.get('stage');frame=dict(frame)
        if (stage=='turn' and self.planner and frame.get('verified') is True and frame.get('account')==self.account
                and not (frame.get('paused') or frame.get('emergency') or frame.get('unresolved_transaction'))):
            try:
                refused=self.revive_refused(frame,now)
            except Exception:
                logging.getLogger('swmanager').exception('%s revive refusal check failed',self.account);refused=None
            if refused is not None:return refused
        if stage=='turn' and frame.get('force_basic_attack') and self.planner:
            from swmanager.world_arena import catalog_decision
            upper={k:v for k,v in frame.get('ready_skills',{}).items()
                   if self.planner.skills.get(str(k),{}).get('slot') in (2,3)}
            retry={**frame,'force_basic_attack':False,'ready_skills':upper,'valid_skill_targets':None}
            if catalog_decision(self.planner,retry,record=False) is not None:
                frame=retry  # Re-select; targeting still requires the next fresh skill mask.
        if (stage=='turn' and self.planner and frame.get('verified') is True and not frame.get('force_basic_attack')
                and frame.get('account')==self.account):
            revived=self.revive_dead_allies(frame)
            if revived is frame:
                frame=self.apply_form_rules(frame)
                frame=self.steer_skill_from_replays(frame)
                frame=self.hold_skills_when_all_protected(frame)
            else:
                frame=revived
        if stage=='turn' and frame.get('account')==self.account and frame.get('verified') is True:
            focus=self.data.get('focus_fire') or {}
            if focus.get('account')!=self.account or focus.get('match_id')!=frame.get('match_id'):
                focus={'account':self.account,'match_id':frame.get('match_id'),'target_uid':None}
                self.data['focus_fire']=focus
            # 2026-11-27 08:48 (user: "숫자가 왔다갔다하면서 다른거치는것도있네"): the focused enemy disappears from the
            # frame for a moment (skill effects hide its bar/arrow) and another enemy was hit. If it is simply not
            # visible (not filtered as protected/provoked) and was last seen above 30 %, wait up to 1.5 s.
            visible={u.get('uid') for u in frame.get('enemies',()) if u.get('uid')}
            fuid=focus.get('target_uid');fhp=focus.get('target_hp')
            if fuid and visible and fuid not in visible and (fhp is None or fhp>FOCUS_MISSING_ALIVE_HP):
                since=focus.setdefault('missing_since',now)
                if 0<=now-since<FOCUS_MISSING_WAIT:
                    return None
            else:
                focus.pop('missing_since',None)
            for uid in note_heal_rebounds(focus,frame.get('enemies',())):
                logging.getLogger('swmanager').info('%s heal rebound: %s recovered to 90%%+ twice after <=70%%; moved behind other targets',
                                                    self.account,uid)
            frame['target_context']={**focus,'traits':target_traits(),'switch':focus.setdefault('switch',{}),
                                     'turn':frame.get('stage_id')}
            selection=self.data.get('selection') or {}
            selected=selection.get('skill_id')
            skill=self.planner.skills.get(str(selected),{}) if self.planner else {}
            if (selection.get('token')==str(frame.get('match_id'))+':'+str(frame.get('stage_id'))
                    and not self.data.get('pending_action') and skill.get('damage') is True and skill.get('slot',1)>1
                    and frame.get('monster_identity_verified') is True and frame.get('combat_state_verified') is True
                    and str(frame.get('actor_id'))==str(frame.get('actor_com2us_id'))
                    and selected in self.planner.monsters.get(str(frame.get('actor_com2us_id')),{}).get('active_skill_ids',())
                    and not (frame.get('paused') or frame.get('emergency') or frame.get('unresolved_transaction'))
                    and isinstance(frame.get('captured_at'),(int,float)) and 0<=now-frame['captured_at']<=self.MAX_FRAME_AGE
                    and any(_names(u.get('buffs'))&{'invincible','invincibility','defend'} for u in frame.get('enemies',()))):
                from swmanager.world_arena import catalog_decision
                if catalog_decision(self.planner,frame,selected) is None:
                    basic=next((sid for sid in self.planner.monsters.get(str(frame.get('actor_com2us_id')),{}).get('active_skill_ids',())
                                if self.planner.skills[str(sid)]['slot']==1 and
                                frame.get('ready_skills',{}).get(sid,frame.get('ready_skills',{}).get(str(sid))) is True),None)
                    if basic is not None:
                        # No target was sent. Select a fresh legal basic; its
                        # next independently read arrow mask still owns targeting.
                        self.data['selection']=None
                        self.data['acked']=[t for t in self.data.get('acked',()) if t!=selection['token']+':skill']
                        frame.update(force_basic_attack=True,valid_skill_targets=None)
        hold=self.pick_hold() if stage=='pick' else frozenset()
        if hold and frame.get('available'):
            # Held favorites (runes not set yet) are never offered to the base controller either.
            frame['available']=[i for i in frame['available'] if i not in hold]
        if stage=='pick' and frame.get('verified'):
            if draft_names_pending(frame):
                key='%s|%s'%(frame.get('match_id'),frame.get('stage_id'))
                wait=self.data.get('draft_name_wait') or {}
                if wait.get('key')!=key:
                    wait={'key':key,'since':now};self.data['draft_name_wait']=wait
                if 0<=now-wait['since']<DRAFT_OPPONENT_NAME_WAIT:
                    return None
            available=[i for i in frame.get('available',[]) if i in self.favorites]
            opponents=tuple((frame.get('monster_ids') or {}).values())
            locked=[i for i in frame.get('tentative',[]) if i in available]
            wanted=None
            if self.account=='account2':
                taken=set(opponents)
                available=[i for i in available if i not in taken]
                # A selected portrait can be off-page after navigation. Keep
                # it in the logical selection without inventing a tap control.
                locked=[i for i in frame.get('tentative',[]) if i in self.favorites and i not in taken]
                available=list(dict.fromkeys(locked+available))
                own=list(frame.get('own',[]))+locked
                remaining=frame.get('pick_count',1)-len(locked)
                all_candidates=[i for i in self.favorites if i not in own and i not in taken and i not in hold]
                desired=self.draft_policy.pick_order(all_candidates,own,self.account,opponents,picks_left=remaining)
                core=self.draft_policy.FIXED_CORE.get(self.account,())
                visible_core=[i for i in core if i in available and i not in own]
                # Secure any currently visible core first. Otherwise look for
                # a remaining core, or the highest ranked opponent response.
                wanted=desired[0] if desired and remaining>0 and not visible_core else None
                self._draft_pick_intent={'match_id':frame.get('match_id'),'opponents':list(opponents),
                    'unavailable_core':[i for i in core if i in taken],
                    'preferred':desired[:5],'own':list(own),'held':sorted(hold)}
                try:
                    self._draft_pick_intent['explain']=self.draft_policy.explain(desired[:6],own,self.account,opponents)
                except Exception:
                    logging.getLogger('swmanager').exception('%s draft explain failed',self.account)
                # A pool swipe costs draft-clock time and the next frame may not
                # realign (2026-11-08: 5th pick lost to the game's auto-pick).
                # Swipe only for a fixed core, or when visible favorites cannot
                # fill this round; otherwise take the best visible favorite.
                visible_enough=len([i for i in available if i not in own])>=max(1,remaining)
                # 2026-11-26 5th loss: picks 4-5 took the 2nd/3rd candidate because Juno/Oliver were off-page.
                # Seek the top candidate too when it is clearly better than the best visible one.
                far_better=False
                if wanted and wanted not in available and visible_enough:
                    try:
                        vis=[i for i in desired if i in available and i not in own][:1]
                        rows={r['id']:r['individual'] for r in (self._draft_pick_intent.get('explain') or [])}
                        if vis and wanted in rows and vis[0] in rows:
                            far_better=rows[wanted]-rows[vis[0]]>=10
                        elif vis and wanted in rows:
                            # 2026-12-04 pick-plan 1단계: the best visible favorite is not even in the top six of the
                            # order (explain covers desired[:6]) -> the wanted one is clearly better. This used to fall
                            # through as 'not far better' (00:24 옥절: 우사 77 off-page, took an unlisted 불퓨바쿠).
                            far_better=True
                    except Exception:
                        far_better=False
                # 2026-11-26 09:05: the far_better pool seek scrolled, the next frame did not realign and the
                # 5th pick hung (input_ack_timeout) -> disabled; the reason is still logged (draft-reasons).
                # 2026-11-27 20:30 re-enabled (user: "다른 픽들이 좀 개념없이 픽을하네"): 28th match took 바네사 13.3 over
                # off-page 소니아 26.8 / 차우 26.5 / 우사 25.2. The 09:05 hang was a scroll_pool left pending across a stage
                # change; accepted() (11-26 09:04) and the None observation guard (11-27 20:25) settle that case now.
                # 2026-12-04 00:0x design 34 §7.16 F6 (user: "그 몬스터가 오른쪽으로 스크롤해서 꺼낼 수도 있는 점"): the
                # opener order (top players' true first picks) is not in the individual score that far_better compares,
                # so an off-page opener was never sought — 옥절 ranked 풍세아라 first in 41 of 60 openers since 12-01 but
                # opened the visible 불바네사/물해강. With nothing visible yet (one pick, full draft clock), seek it.
                opener=not own and not opponents and remaining>0
                # 2026-12-04 pick-plan 1단계 (user: "인식을 잘 못하는 문제도 있어서 랜덤픽도 되고", docs/okjeol/pick-plan-20261204.md):
                # 11-26~12-04 the engine's first choice was not the pick 171 of 1,236 times (12-04: 13.7%), 166 of them
                # with no seek at all — the first choice was off-page and under the 10-point rule (풍세아라 44, 시즈카 9,
                # 불퓨바쿠 9 …). Our pick turn decides in 1-5 s and a seek takes 2.6 s (median, 5.6 s max after F8/F9)
                # of a ~30 s pick clock, so early in this pick turn the off-page first choice is always sought; later
                # the old rules apply. Moves stay capped at 4 per stage (seek_draft_candidate).
                elapsed=self.draft_round_elapsed(frame,now)
                missing=self.data.get('draft_pool_missing') or {}
                early=(elapsed is not None and elapsed<=DRAFT_SEEK_BUDGET
                       and not (missing.get('match')==frame.get('match_id') and wanted in (missing.get('ids') or ())))
                why=('core' if wanted in core else 'opener' if opener else 'not_enough_visible' if not visible_enough
                     else 'far_better' if far_better else 'early' if early else None)
                self._draft_pick_intent.update(visible=[i for i in available if i not in own],
                                               wanted_visible=bool(wanted) and wanted in available,
                                               seek_reason=why if wanted and wanted not in available else None,
                                               round_elapsed=None if elapsed is None else round(elapsed,1))
                if wanted and wanted not in available and why:
                    if self.pool_settling(frame,now):
                        return None
                    seek=self.seek_draft_candidate(frame,wanted,now)
                    if seek:
                        logging.getLogger('swmanager').info('%s draft seek %s off-page reason=%s elapsed=%s dir=%s',
                            self.account,wanted,why,None if elapsed is None else round(elapsed,1),seek[0])
                        frame['pool_seek'],frame['pool_seek_token']=seek
                        return super().plan(frame,now)
            frame['available']=locked+self.draft_policy.pick_order([i for i in available if i not in locked],frame.get('own',[])+locked, self.account,
                opponents,
                picks_left=frame.get('pick_count',1)-len(locked))
            # 2026-12-07: the first choice is ranked over the whole roster (its best partner for a two-pick round may be
            # off-page); re-ranking only the visible page dropped it right after the seek brought it on screen
            # (tests.test_pick_seek_20261204 settled page: sought 35913, picked 22211 because partner 26313 was off-page).
            if wanted and wanted in frame['available'][len(locked):]:
                rest=[i for i in frame['available'][len(locked):] if i!=wanted]
                frame['available']=locked+[wanted]+rest
            frame['available_ordered']=True
        # Base controller still owns legality, account, turn and ACK admission.
        if stage in ('ban','leader') and frame.get('verified') and frame.get('own_turn'):
            identities=frame.get('monster_ids') or {}
            if stage=='ban':
                opponent=frame.get('opponent',[])
                if len(set(opponent))==5:
                    selected = frame.get('selected_ban')
                    if selected in opponent and frame.get('confirm_enabled') is True:
                        chosen = selected
                    else:
                        chosen = self.draft_policy.ban(opponent,identities,frame.get('own',[]),self.account)
                        try:
                            write_draft_reason(self.account,{'kind':'ban','match_id':frame.get('match_id'),'chosen_slot':chosen,
                                'chosen_id':str(identities.get(chosen,chosen)),'own':list(frame.get('own',[])),
                                **self.draft_policy.explain_ban(opponent,identities,frame.get('own',[]),self.account)})
                        except Exception:
                            logging.getLogger('swmanager').exception('%s ban explain failed',self.account)
                    old=self.ban_priority;self.ban_priority=[chosen]
                    # Avoid the older leader-first shortcut replacing this computed order.
                    frame['roster_identity_verified']=False
                    try:return super().plan(frame,now)
                    finally:self.ban_priority=old
            else:
                remaining=frame.get('remaining',[])
                eligible=frame.get('leader_eligible')
                if eligible is None:eligible=self.planner.leader_candidates(remaining,identities,arena_only=True)
                chosen=self.draft_policy.leader(remaining,identities,set(eligible or []),self.account)
                if chosen:frame['remaining']=[chosen]+[i for i in remaining if i!=chosen]
                self.log_final_team(frame,remaining,identities,chosen)
        return super().plan(frame,now)
