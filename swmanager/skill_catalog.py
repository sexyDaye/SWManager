"""Offline SWARFARM skill catalog and precompiled monster combat policies.

This module performs no network, OCR or mouse input. Screen-to-monster binding
and current skill/target availability must be verified by the local adapter.
"""
import hashlib,json,re,time,math
from dataclasses import dataclass,field
from pathlib import Path

CARE_FIRST={'16115':2,'16105':2}   # 2026-11-29 Dark Occult (니키 16115, unawakened 16105): heal+cleanse skill 2 before skill 3 when allies need it
CARE={6:'regeneration',9:'immunity',10:'invincible',12:'shield',13:'endure',14:'defend',15:'soul_protection',17:'attack_bar',34:'cleanse',35:'heal',36:'revive',43:'cooldown_reduce',45:'self_heal',53:'debuff_reduce',59:'damage_reduce',62:'hp_balance'}
CONTROL={24,25,27,28,30,32,44,77,82,83,106,112}
BASIC_BUFFS={1,2,3,4,5,7,11,64,73,89,98}
HOSTILE={18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,37,41,42,44,48,50,57,60,68,74,78,82,83,91,99,106,107,112}
HARD_CC={'Stun','Freeze','Sleep','Silence','Provoke'}


def compile_skill(s):
    effects=[];roles=set();review=[]
    # SWARFARM formulas/hits also describe healing. They are not proof of an
    # enemy attack (Fran S3 and Chasun S2 are explicit regression cases).
    description=s.get('description','').lower()
    attack_pattern=r'\battacks?\s+(?:all|an?|the|each|one|two|three|four|five|enemy|enemies)\b|\battack\s+on\s+(?:an?|the|all)\s+enem|\b(?:inflicts?|deals?|dealing)\b.{0,55}\bdamage\b|\b(?:strikes?|hits?|shoots?|smashes?)\b.{0,45}\b(?:enemy|enemies)\b'
    damage=bool(re.search(attack_pattern,description) or re.match(r'(?:attacks?|strikes?|hits?|inflicts?|deals?|shoots?|slashes?|hurls?|throws?)\b',description) or re.search(r'\bperforms?\b.{0,20}\battack\b',description))
    for detail in s.get('effects',[]):
        e=detail['effect'];eid=e['id']
        # is_buff alone is insufficient: Ignore DEF is marked beneficial but
        # does not make an attack target an ally.
        role=CARE.get(eid) or ('buff' if e.get('type')=='Buff' and eid!=112 else 'control' if eid in CONTROL else 'strip' if eid in (37,42,68,91) else 'debuff' if eid in HOSTILE else 'other')
        if role!='other':roles.add(role)
        effects.append({'id':eid,'name':e['name'],'role':role,'self':bool(detail.get('self_effect')),
            'aoe':bool(detail.get('aoe')),'single':bool(detail.get('single_target')),
            'chance':detail.get('chance'),'conditional':bool(detail.get('on_crit') or detail.get('on_death') or detail.get('random')),
            'note':detail.get('note') or ''})
    ally_effects=[e for e in effects if e['role'] in set(CARE.values())|{'buff'}]
    hostile=[e for e in effects if e['role'] in ('debuff','control','strip') and not e['self']]
    if s.get('passive'):target='passive'
    elif damage or hostile:target='enemy'
    elif ally_effects:
        target='ally' if any(not e['self'] and e['single'] for e in ally_effects) else 'self' if all(e['self'] for e in ally_effects) else 'allies'
    else:target='unknown';review.append('target_not_structured')
    if s.get('random'):review.append('random_skill')
    if s.get('other_skill'):review.append('linked_skill')
    if s.get('slot') not in (1,2,3):review.append('nonstandard_skill_slot')
    text=s.get('description','').lower()
    if any(word in text for word in ('transform','knowledge','demon bag','soul stone','totem','spirit orb')):review.append('special_resource_or_form')
    if any(e['conditional'] for e in effects):review.append('conditional_effect')
    if damage:roles.add('attack')
    rules=[]
    for role,message in [('revive','쓰러진 아군이 있고 부활 가능한 경우'),('cleanse','아군에게 해제 가능한 약화 효과가 있는 경우'),('heal','회복 가능한 아군의 체력이 감소한 경우'),('self_heal','본인 체력이 감소하고 회복 가능한 경우'),('shield','보호막이 없거나 교체 이득을 확인한 경우'),('immunity','면역이 없는 아군이 있는 경우'),('buff','해당 강화 효과가 없는 아군에게'),('strip','제거 가능한 적 강화 효과가 있는 경우'),('control','면역·행동불가 내성을 확인한 적에게'),('attack','공격 가능한 적 중 속성 유리한 대상 우선')]:
        if role in roles:rules.append(message)
    return {'id':s['id'],'com2us_id':s.get('com2us_id'),'name':s['name'],'slot':s.get('slot'),'passive':bool(s.get('passive')),
        'target':target,'damage':damage,'aoe':bool(s.get('aoe')),'base_cooldown':s.get('cooltime'),
        'roles':sorted(roles),'effects':effects,'rules':rules,'review':sorted(set(review)),
        'icon_filename':s.get('icon_filename'),'other_skill':s.get('other_skill'),'description':s.get('description',''),'multiplier_formula':s.get('multiplier_formula'),'scales_with':s.get('scales_with',[])}


def compile_catalog(snapshot):
    path=Path(snapshot);manifest=json.loads((path/'manifest.json').read_text(encoding='utf8'))
    if not manifest.get('complete'):raise ValueError('incomplete_swarfarm_snapshot')
    raw={}
    for endpoint,info in manifest['endpoints'].items():
        content=(path/(endpoint+'.json')).read_bytes()
        if hashlib.sha256(content).hexdigest()!=info['sha256']:raise ValueError('swarfarm_integrity_failure')
        raw[endpoint]=json.loads(content)
    skills={str(s['id']):compile_skill(s) for s in raw['skills']};monsters={}
    override_path=Path(__file__).with_name('skill_overrides.json')
    overrides=json.loads(override_path.read_text(encoding='utf8')) if override_path.exists() else {}
    effect_bank={e['id']:e for e in raw['skill-effects']}
    original_skills={str(s['id']):s for s in raw['skills']}
    for sid,override in overrides.items():
        if sid not in skills:raise ValueError('unknown_override_skill:'+sid)
        skill=skills[sid]
        expected=override.get('description_sha256')
        if expected and hashlib.sha256(original_skills[sid]['description'].encode()).hexdigest()!=expected:raise ValueError('override_description_changed:'+sid)
        if override.get('name') and override['name']!=skill['name']:raise ValueError('override_skill_name_changed:'+sid)
        for key in ('target','damage','roles','review','rules','requires'):
            if key in override:skill[key]=override[key]
        if 'effects' in override:
            skill['effects']=[{'id':e['id'],'name':effect_bank[e['id']]['name'],'role':e['role'],'self':e.get('self',False),'aoe':e.get('aoe',False),'single':e.get('single',False),'chance':100,'conditional':e.get('conditional',False),'note':e.get('note','')} for e in override['effects']]
        skill['override_note']=override['evidence']
    for m in raw['monsters']:
        profile=[skills[str(i)] for i in m['skills']]
        monsters[str(m['com2us_id'])]={'id':m['id'],'com2us_id':m['com2us_id'],'name':m['name'],'element':m['element'],
            'image_filename':m.get('image_filename'),'archetype':m.get('archetype'),'awaken_level':m.get('awaken_level'),'base_stats':{k:m.get(k) for k in ('base_hp','base_attack','base_defense','speed')},'leader_skill':m.get('leader_skill'),'transforms_to':m.get('transforms_to'),
            'skill_ids':m['skills'],'active_skill_ids':[s['id'] for s in profile if not s['passive']],
            'review_skill_ids':[s['id'] for s in profile if s['review']],
            'strategy':[{'slot':s['slot'],'skill_id':s['id'],'target':s['target'],'when':s['rules'],'review':s['review']} for s in profile if not s['passive']]}
    return {'schema':1,'source':manifest['source'],'fetched_at':manifest['fetched_at'],'snapshot':manifest['snapshot'],
        'monsters':monsters,'skills':skills,'notice':'효과 기반 휴리스틱. 이미지 식별·실전 입력 검증을 대체하지 않습니다.'}


@dataclass
class UnitState:
    id:str
    hp:float
    alive:bool=True
    selectable:bool=True
    affinity:str='unknown'
    buffs:set=field(default_factory=set)
    debuffs:set=field(default_factory=set)
    heal_blocked:bool=False
    revive_blocked:bool=False
    immunity:bool=False
    cleanse_blocked:bool=False
    attack_bar:float|None=None
    cooldowns:dict=field(default_factory=dict)
    cooldown_immune:set=field(default_factory=set)
    uid:str|None=None
    com2us_id:str|int|None=None
    identity_verified:bool=False
    status_turns:dict=field(default_factory=dict)   # design 25 §15: remaining turns per read status

# Monster -> skill slot used whenever it is ready (user rules).
def is_totem_skill(s):
    """Totemist family 4th skill (Sea/Volcanic/Grassland/Sun/Half Moon Tribe Totem)."""
    return s.get('slot')==4 and 'Totem' in str(s.get('name','')) and s.get('target') in ('enemy','ally','allies','self')


FORCED_SLOT={'19714':3}   # 빛해왕 (Light Pontos): skill 3 before skill 2 (2026-11-11)
# 2026-12-10 19:5x 훈익 (user: "물음양은 3번스킬먼저써야하는데 2번스킬먼저씀"): water Onmyoji Shizuka 25011 skill 3
# (All Things in Nature, allies) goes first whenever ready. Its catalog 'requires: battle_effect_history' was never
# supplied by any adapter, so it could never be chosen; the forced slot below does not depend on it.
FORCED_SLOT['25011']=3
# Same report, wind Totemist Riley: the tribe totem (slot 4, all allies) is used as soon as the 3 totems are full.
# Every Totemist (25601-25605 unawakened ids, 25611-25615 awakened) shares the mechanic.
FORCED_SLOT.update({m:4 for m in ('25601','25602','25603','25604','25605','25611','25612','25613','25614','25615')})

# 2026-12-04 23:3x (user: "물드루이드 스킬다있는데 평타친거 오류아냐"): the Druid family's skills 2/3 say "transform"
# (druid <-> beast stance), which set 'special_resource_or_form' and blocked them, so 옥절's Abellio used skill 1 on
# all 5 turns of 850d3387 with 2 and 3 ready. The stance changes no skill slot or cooldown (design 24 class C), so a
# verified ready icon is enough, as for totems. Druid and beast-stance ids, every element.
DRUID_STANCE=frozenset({'22211','22212','22213','22214','22215','22311','22312','22313','22314','22315'})


# 2026-12-05 10:1x (user: "물사령 죽기전에 제물의무구 쓸수있었는데도 안쓰고 평타치네 … 특정몬스터의문제가아닌걸로보임"):
# 329 active catalog skills (235 ids) have target 'unknown' (swarfarm text not structured) and choose() skips them
# forever - 라미에라 31311 S2 '제물의 무구' (AoE damage) was ready and skill 1 was used. Their Korean skill text
# (data-reference/skill-kb-ko.json, same slot) gives the side: an attack/damage word -> enemy damage skill; else
# ally words -> ally; else self words -> self. Only 'unknown' targets change; the live arrow mask still decides
# which unit is clickable. Marked review 'target_inferred_ko' (design 24 12-05 section).
ATTACK_WORDS=('공격','피해','협공','돌진','찌르기','사격','거둬')
def infer_unknown_targets(catalog,ko_path=None):
    try:
        path=Path(ko_path) if ko_path else Path(__file__).resolve().parents[1]/'data-reference/skill-kb-ko.json'
        ko=json.loads(path.read_text(encoding='utf8')).get('monsters',{})
    except Exception:
        return catalog
    skills=dict(catalog['skills']);changed=0
    for mid,monster in catalog['monsters'].items():
        texts={x.get('slot'):x.get('text_ko') or '' for x in ((ko.get(str(mid)) or {}).get('skills') or ()) if isinstance(x,dict)}
        for sid in monster.get('active_skill_ids',()):
            sk=skills.get(str(sid))
            if not sk or sk.get('target')!='unknown' or sk.get('passive'):continue
            text=texts.get(sk.get('slot')) or ''
            if not text:continue
            if ('적' in text and any(w in text for w in ATTACK_WORDS)) or '협공' in text:   # 협공 = joint attack
                patch={'target':'enemy','damage':True,'roles':sorted(set(sk.get('roles') or ())|{'attack'})}
            elif '아군' in text:patch={'target':'ally'}
            elif '자신' in text or '나에게' in text:patch={'target':'self'}
            else:continue
            sk=dict(sk);sk.update(patch);sk['review']=[r for r in sk.get('review',[]) if r!='target_not_structured']+['target_inferred_ko']
            skills[str(sid)]=sk;changed+=1
    return {**catalog,'skills':skills} if changed else catalog


# 2026-12-05 11:4x skill audit (user: "모든몬스터들 특히 변신형. 제데로 스킬을 안쓰는거에대해 전수조사하고 조치하도록해"):
# swarfarm structure misread these roster skills, so choose() never used them although the panel read them ready.
#  - 다이아나 21513 S4 / 21613 S4: form switch + instant extra turn (target 'unknown' -> never a candidate; ready on
#    12 evidence turns, used 0). A free action: self target, ranked after the form's other ready skills 2/3 so the
#    extra turn is not spent switching back and forth (FORM_SWITCH in choose()).
#  - 연홍 18314 S3 929 "Fills up the Attack Bar of an ally target and yourself and recovers HP by 50%": every effect
#    was marked self -> target 'self' with heal -> the actor's unread HP removed it (ready 13, used 0). Ally target.
#  - 다이아나 21513 S2 1707 "Creates a shield … on all allies": self -> allies.
FORM_SWITCH=frozenset({1677,1697})
def correct_misread_skills(catalog):
    skills=dict(catalog['skills']);changed=False
    def patch(sid,**kw):
        nonlocal changed
        s=skills.get(str(sid))
        if not s:return
        s=dict(s);s.update(kw);s['review']=sorted(set(s.get('review',()))-{'target_not_structured','special_resource_or_form'}|{'audit_20261205'})
        skills[str(sid)]=s;changed=True
    for sid in FORM_SWITCH:
        if (skills.get(str(sid)) or {}).get('target')=='unknown':patch(sid,target='self',roles=['form_switch'])
    s=skills.get('929')
    if s and s.get('target')=='self':
        patch(929,target='ally',effects=[dict(e,self=False,single=True) if e['role']=='attack_bar' else e for e in s['effects']])
    s=skills.get('1707')
    if s and s.get('target')=='self':
        patch(1707,target='allies',effects=[dict(e,self=False,aoe=True) if e['role']=='shield' else e for e in s['effects']])
    # 2026-12-07 11:1x 옥절 331be4 T4 (user: "물드루 스킬도 안쓰고 뭐하니"): Abellio 22211 S3 2011 'Wild Cure' heals all
    # allies, but its "provokes all enemies" rider made the target 'enemy': skill 3 was selected and six enemy taps did
    # nothing (the game shows the arrows on our allies). The same skill of the other stance (2021) is 'allies'; Pater
    # 2025 and Taranys 2023 have the same split. Take the other stance's target/effects/roles.
    for bad,good in ((2011,2021),(2025,2015),(2023,2013)):
        b=skills.get(str(bad));g=skills.get(str(good))
        if b and g and b.get('target')=='enemy' and g.get('target') in ('ally','allies'):
            patch(bad,target=g['target'],effects=g['effects'],roles=g['roles'])
    # 2026-12-10 20:0x 훈익 (user: "삼라만상 적 클릭도 안하고 문제가있네"): Shizuka 25011 S3 3080 'All Things in Nature'
    # hits every enemy and buffs every ally, but the game still waits for an ENEMY tap (arrows over the enemies). It was
    # 'allies' (no tap), so the skill stayed selected and the turn idled.
    s=skills.get('3080')
    if s and s.get('target')!='enemy':patch(3080,target='enemy')
    # 2026-12-14 Special League 20-star check (user: "리스트줬던 모든몬스터들 스킬 사용방법에대해서 미리 테스트", design 43):
    # dark Miho 15035 S2 2357 'Chain Attack' hits twice (3.9*ATK) but swarfarm lists only the ATB-decrease effect, so it
    # compiled as damage=False: no finishing bonus and it was not withheld from an invincible enemy. Mark it an attack.
    s=skills.get('2357')
    if s and s.get('damage') is False and s.get('multiplier_formula'):
        patch(2357,damage=True,roles=sorted(set(s.get('roles') or ())|{'attack'}))
    return {**catalog,'skills':skills} if changed else catalog


@dataclass(frozen=True)
class Decision:
    skill_id:int
    slot:int
    target_id:str|None
    score:float
    reason:str

class SkillPlanner:
    def __init__(self,catalog):
        from .linked_skills import prepare_twin_angels
        catalog=correct_misread_skills(infer_unknown_targets(prepare_twin_angels(catalog)))
        self.catalog=catalog;self.monsters=catalog['monsters'];self.skills=catalog['skills']
        # Prepare once. No description parsing or catalog scans during draft.
        self.leader_holders=frozenset(k for k,m in self.monsters.items() if m.get('leader_skill'))
        self.arena_leaders=frozenset(k for k,m in self.monsters.items()
            if m.get('leader_skill') and m['leader_skill'].get('area') in ('General','Arena','Element'))

    def leader_candidates(self,roster,identities=None,arena_only=False):
        identities=identities or {}
        eligible=self.arena_leaders if arena_only else self.leader_holders
        return [unit for unit in roster if str(identities.get(unit,unit)) in eligible]
    @classmethod
    def load(cls,path):
        path=Path(path);raw=path.read_bytes();mp=path.with_name('catalog.manifest.json')
        if mp.exists() and hashlib.sha256(raw).hexdigest()!=json.loads(mp.read_text())['catalog_sha256']:raise ValueError('compiled_catalog_integrity_failure')
        return cls(json.loads(raw))
    def static_block(self,monster_id,sid):
        """Why choose() can NEVER use this active skill whatever the screen shows (same filters, no live facts), or
        None. 2026-12-05: used by the roster audit test and the live 'ready skill skipped' log."""
        s=self.skills.get(str(sid))
        if s is None:return 'unknown_skill'
        if s['passive']:return 'passive'
        if s['slot'] not in (1,2,3,4):return 'slot_%s'%s['slot']
        if s['target']=='unknown':return 'target_unknown'
        stance=str(monster_id) in DRUID_STANCE and 'linked_skill' not in s['review']
        flagged=set(s['review'])&{'linked_skill','special_resource_or_form'}
        if s['slot']>1 and not is_totem_skill(s) and not stance and flagged:return 'review:'+','.join(sorted(flagged))
        if s.get('requires'):return 'requires:'+','.join(s['requires'])
        return None

    def choose(self,monster_id,actor,allies,enemies,ready,valid_targets=None,silenced=False,provoked=False,verified_context=None,target_context=None):
        """ready and target masks come from this turn's verified UI, not DB cooldowns.
        valid_targets maps skill IDs to currently clickable unit IDs. Missing
        masks permit normal selectable units, never override an explicit empty set.
        """
        profile=self.monsters.get(str(monster_id))
        if profile is None:return None
        choices=[];verified_context=verified_context or set()
        for sid in profile['active_skill_ids']:
            s=self.skills[str(sid)]
            if not set(s.get('requires',[])).issubset(verified_context):continue
            totem=is_totem_skill(s)
            # 2026-12-05 09:4x (user: "파르잔야처럼 변신캐릭은 지금보니까 변신을안하네"): an active 4th skill (파르잔야
            # 'The Sea Thunderer' state + extra turn, 기린검사 'Divine Slash Ultimate') was never a candidate although the
            # panel read it ready and top players use it (replay policy learned slot 4 on every 파르잔야 turn). The
            # verified ready icon is the proof, as for totems; unstructured targets (다이애나's form switch) stay out.
            if ready.get(sid) is not True or s['passive'] or s['slot'] not in (1,2,3,4) or s['target']=='unknown':continue
            if (silenced or provoked) and s['slot']!=1:continue
            # Known special resources/forms need an explicit adapter/override;
            # a generic role score cannot authorize those higher skills.
            # Exception (user 2026-11-25 "토템류는 0번 … 반짝거려도 사용한적이없음"): a Totemist's tribe
            # totem only appears (4th box, left of skill 1) once its gauge is full, so a verified ready
            # icon is the proof the resource is there.
            stance=str(monster_id) in DRUID_STANCE and 'linked_skill' not in s['review']
            if s['slot']>1 and not totem and not stance and set(s['review'])&{'linked_skill','special_resource_or_form'}:continue
            allowed=None if valid_targets is None else valid_targets.get(sid,set())
            if (s['target']=='ally' and 'defend' in s['roles']
                    and sum(1 for u in allies if u.alive)<2):
                # 2026-11-20 user report: Chandra/Beast Monk 'Defend' protects another
                # ally only. Alone, it was selected and the ally tap did nothing
                # (turn idled 9 s). Without a second living ally it is not offered.
                continue
            pool=allies if s['target']=='ally' else [actor] if s['target']=='self' else enemies if s['target']=='enemy' else allies
            no_target=s['target'] in ('self','allies')
            # 2026-11-11: the acting monster's own HP is not read in World Arena,
            # so a self-buff (Manon's 2: DEF up + immunity) was never offered.
            # HP-independent self skills may use the actor with unknown HP.
            hp_free=s['target']=='self' and not set(s['roles'])&{'heal','self_heal','hp_balance','revive','regeneration'}
            candidates=[u for u in pool if ((math.isfinite(u.hp) and 0<=u.hp<=1) or (hp_free and u is actor))
                        and (no_target or (u.selectable and (allowed is None or u.id in allowed)))]
            if (not candidates and s['target']=='allies' and 'revive' not in s['roles']
                    and not any(math.isfinite(u.hp) for u in allies)):
                # 2026-12-05 skill audit: no ally bar was read (allies=[]) and the team-wide skill of 우사 S3 /
                # 퓨어바닐라 S2 lost to skill 1 (5 turns). The team skill needs no target; the caster stands in.
                candidates=[actor]
            if s['target']=='enemy':
                candidates=[u for u in candidates if u.alive]
                from rta_local.policy import is_blocked_cooldown_attack
                candidates=[u for u in candidates if not is_blocked_cooldown_attack(s,u)]
                # Design 25 §12 (2026-11-25 user: "풍라클은 적이 면역일때 2번,3번 스킬 쓰면안되잖아"):
                # bomb / detonator / pure debuff skills are not used on an immune target, damage
                # skills not on an invincible/defended one (rules from the Korean skill text).
                if s['slot']>1:
                    from rta_local.skill_rules import wasted
                    cid=profile.get('com2us_id') or monster_id
                    candidates=[u for u in candidates if not wasted(cid,s['slot'],u)]
                if not candidates:continue
                # Provoke's valid-target mask wins over element preference.
                if target_context is not None:
                    from rta_local.policy import focus_target_order
                    candidates=focus_target_order(candidates,target_context,skill=s)
                    target=candidates[0];why=['무적 제외 → 방깎 우선 → 딸피 우선 · 집중']
                elif getattr(self,'target_policy','affinity')=='debuff_hp':
                    from rta_local.policy import target_order
                    candidates=target_order(candidates,account=getattr(self,'target_account',None))
                    target=candidates[0];why=['무적 제외 → 방깎 우선 → 딸피 우선 · 속성 무관']
                else:
                    # 2026-11-20 user rule (all modes, one engine): the challenge/SWC
                    # default sorted by element first and left 1-30% enemies alive
                    # (98 challenge + 7 SWC turns today). Same kill order as ranked.
                    from rta_local.policy import focus_target_order
                    candidates=focus_target_order(candidates,{},skill=s)
                    target=candidates[0];why=['무적 제외 → 딸피(30%) 우선 → 방깎 → 낮은 체력']
                score=10+s['slot']*2
                if s['damage']:score+=8
                if s['damage'] and math.isfinite(target.hp):
                    # 2026-11-30 11:40 옥절 10th: 페데리카 at 2-7% for 3 turns while supports used heals/buffs (an
                    # attack scored 10-40, a heal up to 160) -> she came back to 36%. A finishing hit now outranks
                    # routine care; an emergency heal (ally < 35%: +100) still wins.
                    if target.hp<=.15:score+=90;why.append('마무리')
                    elif target.hp<=.30:score+=40;why.append('마무리 가능')
                for e in s['effects']:
                    if e['self'] or e['conditional']:continue
                    probability=1 if e['chance'] is None else min(1,e['chance']/100)
                    if e['role']=='strip' and target.buffs:score+=35*probability;why.append('적 강화 해제')
                    elif e['role']=='control' and not target.immunity:score+=20*probability;why.append('행동 제어')
                    elif e['role']=='debuff' and not target.immunity:score+=8*probability
                for e in s['effects']:
                    if e['conditional']:continue
                    if e['role'] in ('heal','self_heal'):
                        helped=[actor] if e['self'] else [u for u in allies if u.alive] if e['aoe'] else []
                        hurt=[u for u in helped if not u.heal_blocked and u.hp<.85]
                        if hurt:
                            score+=max((1-u.hp)*60 for u in hurt)
                            if min(u.hp for u in hurt)<.35:score+=80
                            why.append('공격과 동시 회복')
                choices.append(Decision(sid,s['slot'],target.id,score,' / '.join(why)));continue
            revive='revive' in s['roles']
            candidates=[u for u in candidates if not u.alive and not u.revive_blocked] if revive else [u for u in candidates if u.alive]
            if not candidates:continue
            # User allows arbitrary care targets. Prefer useful targets when
            # reliable health/buff evidence is available; do not wait for an optimum.
            scored=[]
            for target in candidates:
                affected=[u for u in allies if u.alive] if s['target']=='allies' else [target]
                score=0;why=[]
                for e in s['effects']:
                    if e['conditional']:continue
                    units=[actor] if e['self'] else affected
                    role=e['role']
                    if role=='revive' and not target.alive and not target.revive_blocked:score+=140;why.append('부활')
                    if role in ('heal','self_heal','regeneration'):
                        hurt=[u for u in units if u.alive and not u.heal_blocked and u.hp<.85]
                        if hurt:
                            score+=sum((1-u.hp)*60 for u in hurt)/max(1,len(units))
                            if min(u.hp for u in hurt)<.35:score+=100
                            why.append('체력 회복')
                    if role in ('cleanse','debuff_reduce'):
                        removable=[d for u in units if not u.cleanse_blocked for d in u.debuffs]
                        if removable:score+=35+12*sum(d in HARD_CC for d in removable);why.append('약화 해제')
                    if role in ('shield','immunity','invincible','endure','defend','soul_protection','damage_reduce'):
                        missing=sum(e['name'] not in u.buffs and not (role=='immunity' and u.immunity) for u in units)
                        if missing:score+=20*missing/max(1,len(units));why.append('아군 보호')
                    if role=='buff':
                        missing=sum(e['name'] not in u.buffs for u in units)
                        if missing:score+=15*missing/max(1,len(units));why.append('강화 효과')
                    if role=='hp_balance':
                        gain=max(actor.hp,target.hp)-min(actor.hp,target.hp)
                        if actor.id!=target.id and gain>.15:score+=gain*100+(80 if min(actor.hp,target.hp)<.35 else 0);why.append('체력 균등화')
                    if role=='attack_bar':
                        gain=sum(1-u.attack_bar for u in units if u.attack_bar is not None and 0<=u.attack_bar<.9)
                        if gain>0:score+=gain*20;why.append('공격 게이지 지원')
                        elif not e['self'] and s['target']=='ally' and target.id!=actor.id:
                            # Bars unread (World Arena): the skill also fills the actor, so give it to another ally.
                            score+=5;why.append('공격 게이지 지원')
                    if role=='cooldown_reduce':
                        count=sum(min(v,3) for u in units for k,v in u.cooldowns.items() if type(v) is int and v>0 and k not in u.cooldown_immune)
                        if count:score+=min(60,count*8);why.append('쿨타임 회복')
                if score==0 and (s['slot']>1 or s.get('linked_form')=='horn') and not revive:
                    score=1;why.append('현재 가용 연계 지원' if s.get('linked_form')=='horn' else '사용 가능한 상위 스킬 우선')
                if score>0:scored.append(Decision(sid,s['slot'],None if s['target'] in ('self','allies') else target.id,score,' / '.join(dict.fromkeys(why))))
            if scored:choices.append(max(scored,key=lambda c:c.score))
        forced=FORCED_SLOT.get(str(monster_id))
        if forced and not (silenced or provoked):
            for sid in profile['active_skill_ids']:
                s=self.skills[str(sid)]
                if (s['slot']==forced and ready.get(sid) is True and not s['passive']
                        and s['target'] in ('self','allies')):
                    # User 2026-11-11: this monster's skill 3 always goes before 2.
                    return Decision(sid,s['slot'],None,999,'사용자 지정 우선 스킬')
                if s['slot']==forced and ready.get(sid) is True and not s['passive'] and s['target']=='enemy':
                    # 2026-12-10 (Shizuka S3, AoE that still needs an enemy tap): the enemy the engine would hit now
                    # (its best enemy-target choice), else the first living, currently tappable enemy.
                    allowed=None if valid_targets is None else valid_targets.get(sid,set())
                    def tappable(uid):return allowed is None or uid in allowed
                    ids={u.id for u in enemies if u.alive}
                    best=[c for c in sorted(choices,key=lambda c:-c.score) if c.target_id in ids and tappable(c.target_id)]
                    target=best[0].target_id if best else next((u.id for u in enemies if u.alive and u.selectable and tappable(u.id)),None)
                    if target is not None:return Decision(sid,s['slot'],target,999,'사용자 지정 우선 스킬')
        # 2026-11-29 (user: 암오컬트 2번 스킬은 아군 HP가 없거나 아군이 악화효과 걸렸을 때 우선): monster -> care slot that
        # goes first when any living ally is below 50% HP or carries a removable debuff.
        care_slot=CARE_FIRST.get(str(monster_id))
        care_needed=bool(care_slot) and any(u.alive and (u.hp<.5 or (u.debuffs and not u.cleanse_blocked)) for u in allies)
        def priority(choice):
            if care_needed and choice.slot==care_slot:
                return (True,True,9,choice.score)
            # User policy: a usable active 3 precedes 2, then 1. A generic
            # basic-attack control score must not silently demote an active 3.
            # Immediate revive, critical care and disabling-debuff cleanse are
            # explicit exceptions; unavailable/passive skills never enter here.
            urgent=('부활' in choice.reason or
                (choice.score>=100 and any(word in choice.reason for word in ('회복','균등화'))) or
                ('약화 해제' in choice.reason and any(set(u.debuffs)&HARD_CC for u in allies if u.alive)))
            if choice.skill_id in FORM_SWITCH:return (True,False,1.5,choice.score)
            return (choice.slot>1,bool(urgent),choice.slot,choice.score)
        return max(choices,key=priority) if choices else None


LEADER_TIERS={'Attack Speed':3,'HP':2}

def leader_value(monster,roster_monsters=()):
    """2026-11-20 user rule (all modes): 1) Attack Speed lead, 2) HP lead, 3) any
    other lead usable in Arena. Guild/Dungeon/World Boss leads do not count.
    An element-only lead ranks after a general/arena lead of the same kind.

    2026-12-16 (design 33, 12-16 section): an element-only lead that covers fewer than 3 of the fielded four drops
    below every team-wide lead (tier 0). Before, the tier was compared first, so 갑수's Dark-only HP +50% (often on
    갑수 alone or one more) outranked 조세핀's accuracy / 퓨어바닐라's resistance lead for all four. 옥절 with such a
    lead: 16/44 (36%) vs 53% otherwise (12-07~: 8/29 vs 132/246); top-player replays with both kinds available led
    with the narrow one in 47 of 750 teams (6%), won 43% doing so vs 50%."""
    lead=(monster or {}).get('leader_skill') or {}
    area=lead.get('area')
    if area not in ('General','Arena','Element'):return None
    tier=LEADER_TIERS.get(lead.get('attribute'),1)
    scope=1
    if area=='Element' or lead.get('element'):
        covered=sum(m.get('element')==lead.get('element') for m in roster_monsters) if roster_monsters else 0
        scope=0 if covered<3 else .5
        if scope==0:
            tier=0
    return (tier,scope,lead.get('amount') or 0)

def best_leader(monsters,remaining,identities=None,speed_capped=False):
    """speed_capped: our own speed cap (e.g. Leo) makes a speed lead worthless."""
    identities=identities or {}
    roster=[monsters.get(str(identities.get(u,u)),{}) for u in remaining]
    scored=[(leader_value(monsters.get(str(identities.get(u,u)),{}),roster),u) for u in remaining]
    if speed_capped:
        scored=[((1 if v and v[0]==3 else v[0],)+tuple(v[1:]) if v else v,u) for v,u in scored]
    scored=[(v,u) for v,u in scored if v is not None]
    return max(scored,key=lambda p:p[0])[1] if scored else None
