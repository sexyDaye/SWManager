"""World Arena policy. Inputs are verified screen facts, never guessed slots."""
from dataclasses import dataclass

DRAFT_ORDERS={'first':(1,2,2),'second':(2,2,1)}

@dataclass(frozen=True)
class Skill:
    slot:int
    passive:bool=False
    cooldown:int=0
    target:str='enemy'
    verified:bool=True

@dataclass(frozen=True)
class Target:
    id:str
    hp:float
    affinity:str='unknown'
    alive:bool=True
    selectable:bool=True


def picks(favorites,own,opponent,available,count):
    if count not in (1,2) or len(set(own))!=len(own) or len(own)+count>5:raise ValueError('invalid_draft')
    excluded=set(own)|set(opponent);allowed=set(available)
    result=[]
    for monster in favorites:
        if monster not in excluded and monster in allowed and monster not in result:
            result.append(monster)
            if len(result)==count:return result
    raise ValueError('insufficient_available_favorites')


def ban(opponent,priority=()):
    if len(opponent)!=5 or len(set(opponent))!=5:raise ValueError('ban_requires_five')
    return next((m for m in priority if m in opponent),opponent[0])


def skill_choice(skills):
    # An unknown/passive slot can never authorize an input. This supports two
    # active skills and a passive third slot without trying the passive icon.
    options=[s for s in skills if s.verified is True and s.passive is False and type(s.cooldown) is int and s.cooldown==0 and type(s.slot) is int and s.slot in (1,2,3) and s.target in ('enemy','ally','self','all')]
    return max(options,key=lambda s:s.slot) if options else None


def target_choice(skill,enemies,allies):
    if skill.target in ('self','all'):return None
    candidates=[t for t in (allies if skill.target=='ally' else enemies) if t.alive and t.selectable and 0<=t.hp<=1]
    if skill.target=='ally':return next(iter(candidates),None)
    # The game's currently displayed arrow already reflects the attacking
    # monster. Recompute it each turn; never infer from a prior actor's color.
    known=[t for t in candidates if t.affinity in ('green','yellow','red')]
    return min(known,key=lambda t:({'green':0,'yellow':1,'red':2}[t.affinity],t.hp,t.id)) if known else next(iter(candidates),None)


class WingBudget:
    """Persist this state per session; only confirmed results count as completed."""
    def __init__(self,data=None,account='account1'):
        self.account=account;self.data=dict(data or {'limit':30,'completed':0,'pending':None,'results':[]})
        if self.data.setdefault('account',account)!=account:raise ValueError('world_arena_budget_account_mismatch')
    # 2026-12-04 22:4x practice (user: "일반전 돌리면 월드아레나 날개없이도 밴픽해볼수있는데 … 검수 요청있을때까지 돌려줘요"):
    # 일반전 (normal match) spends no wing, so a practice budget queues at 0 wings and a settled result keeps the count.
    def practice(self):return self.data.get('practice') is True
    def wings_after(self,pending):
        return pending['before'] if self.practice() else pending['before']-1
    def can_queue(self,account,wings):
        return account==self.account and type(wings) is int and (0 if self.practice() else 1)<=wings<=30 and (self.data.get('until_empty') is True or self.data['completed']<self.data['limit']) and self.data['pending'] is None
    def reserve(self,match,wings):
        if not match or not self.can_queue(self.account,wings):raise ValueError('world_arena_budget_blocked')
        self.data['pending']={'id':match,'before':wings}
    def settle(self,match,wings,result,reset_from_day=None,observed_day=None):
        if match in self.data['results']:return False
        p=self.data['pending']
        reset=False
        if reset_from_day and observed_day:
            from datetime import date
            reset=(p and p.get('queued_day')==reset_from_day
                   and date.fromisoformat(reset_from_day)<date.fromisoformat(observed_day) and wings in (29,30))
        if not p or p['id']!=match or type(wings) is not int or (wings!=self.wings_after(p) and not reset) or result not in ('victory','defeat','draw'):
            raise ValueError('world_arena_result_unverified')
        self.data['results'].append(match);self.data['completed']+=1;self.data['pending']=None
        return True


@dataclass(frozen=True)
class Action:
    kind:str
    value:object
    token:str


class Controller:
    MAX_FRAME_AGE = .75
    """Pure planner for the fast local loop. Every input requires an observed ACK.

    No pixel coordinates are embedded here. The screen adapter must supply
    verified identity, stage/turn IDs and clickable controls from a fresh frame.
    An unresolved action is held across reconnects, not silently replayed.
    """
    def __init__(self,account,favorites,ban_priority=(),data=None,planner=None,allowed_account=None):
        if account not in {'account1','account2','account3'} or (allowed_account is not None and account!=allowed_account):raise ValueError('world_arena_account_not_allowed')
        # 2026-12-09 design 36: 훈익 (slot 3) owns 6 level-40 monsters; 5 picks + 1 spare is the floor (the game
        # auto-picks when the opponent took ours, 11-11 note). Every other account has 14+ favorites.
        if len(set(favorites))<6:raise ValueError('at_least_six_favorites_required')
        self.planner=planner
        self.account=account;self.favorites=list(dict.fromkeys(favorites));self.ban_priority=ban_priority
        self.data=data if data is not None else {}
        if self.data.setdefault('account',account)!=account:raise ValueError('world_arena_controller_account_mismatch')
        self.data.setdefault('budget',WingBudget(account=account).data)
        self.budget=WingBudget(self.data['budget'],account=account);self.data['budget']=self.budget.data
        self.data.setdefault('pending_action',None);self.data.setdefault('acked',[])
        self.data.setdefault('selection',None)

    def acknowledge(self,token,verified):
        pending=self.data['pending_action']
        if verified is not True or not pending or pending['token']!=token:return False
        self.data['acked'].append(token);self.data['pending_action']=None
        return True

    def emit(self,kind,value,token):
        if token in self.data['acked']:return None
        action=Action(kind,value,token)
        self.data['pending_action']={'kind':kind,'value':value,'token':token}
        return action

    def plan(self,frame,now):
        if (frame.get('verified') is not True or frame.get('account')!=self.account
                or frame.get('paused') or frame.get('emergency') or frame.get('unresolved_transaction')
                or not isinstance(frame.get('captured_at'),(int,float))
                or not 0<=now-frame['captured_at']<=self.MAX_FRAME_AGE):return None
        if self.data['pending_action']:return None
        stage=frame.get('stage');match=frame.get('match_id');stage_id=frame.get('stage_id')
        if stage=='spectator_notice' and match:
            self.data['spectator_interrupted_queue']=match if self.budget.data.get('pending') else None
            return self.emit('decline_spectator',False,match+':spectator_notice:no')
        if stage=='lobby':
            deferred=self.data.get('deferred_result')
            if deferred:
                if not self.budget.data.get('pending'):return None
                if frame.get('wings')!=self.budget.wings_after(self.budget.data['pending']):return None
                self.budget.settle(deferred['match_id'],frame['wings'],deferred['result'])
                self.data['deferred_result']=None
                return None
            pending=self.budget.data.get('pending')
            if (pending and pending['id']==match and self.data.get('spectator_interrupted_queue')==match
                    and frame.get('mode')=='ranking' and frame.get('wings')==pending['before']):
                return self.emit('queue',None,match+':queue_after_spectator')
            if (frame.get('mode')!=('practice' if self.budget.practice() else 'ranking')
                    or not self.budget.can_queue(self.account,frame.get('wings'))):return None
            if not match:return None
            # Persist reserve + returned Action atomically BEFORE dispatch.
            self.budget.reserve(match,frame['wings'])
            return self.emit('queue',None,match+':queue')
        pending=self.budget.data['pending']
        if not pending or not match or pending['id']!=match or not stage_id:return None
        token=match+':'+stage_id
        if stage=='engraving_warning' and frame.get('allow_incomplete_engraving') is True:
            if frame.get('remember_state')=='unchecked':return self.emit('remember_notice',None,token+':remember')
            if frame.get('remember_state')=='checked' and frame.get('confirm_enabled') is True:
                return self.emit('confirm_notice',None,token+':confirm')
            return None
        if stage in ('matching','opponent_pick','animation','opponent_turn'):return None
        if stage in ('pick','ban','leader','turn') and frame.get('own_turn') is not True:return None
        if stage=='pick':
            own=frame.get('own',[]);opponent=frame.get('opponent',[])
            current=frame.get('tentative',[])
            if (self.account=='account2' and frame.get('pool_verified') is True
                    and frame.get('pool_seek') in {'left','right'} and frame.get('pool_seek_token')
                    and frame.get('confirm_enabled') is False):
                return self.emit('scroll_pool',frame['pool_seek'],frame['pool_seek_token'])
            if (frame.get('confirm_enabled') is True and len(current)==frame.get('pick_count')
                    and len(set(current))==len(current) and all(m in self.favorites and m not in own
                    and m not in opponent for m in current)):
                return self.emit('confirm_pick',None,token+':confirm')
            available=frame.get('available',[])
            order=[m for m in available if m in self.favorites] if frame.get('available_ordered') is True else self.favorites
            try:selected=picks(order,own,opponent,available,frame.get('pick_count'))
            except ValueError as exc:
                if str(exc)!='insufficient_available_favorites':raise
                # Pausing mid-draft abandons the match (auto-picks, then a
                # forced loss). Prefer any other identified own monster.
                try:selected=picks(list(available),own,opponent,available,frame.get('pick_count'))
                except ValueError:return None
            # One click per observation. The next frame must independently
            # report the selected portrait before confirmation is permitted.
            missing=[m for m in selected if m not in current]
            if missing:return self.emit('pick',missing[0],token+':pick:'+missing[0])
            if len(current)==len(selected) and set(current)==set(selected) and frame.get('confirm_enabled') is not False:
                return self.emit('confirm_pick',None,token+':confirm')
        if stage=='ban':
            opponent=frame.get('opponent',[])
            leaders=self.planner.leader_candidates(opponent,frame.get('monster_ids')) if self.planner and frame.get('roster_identity_verified') is True else []
            choice=ban(opponent,leaders or self.ban_priority)
            if frame.get('selected_ban')==choice:return self.emit('confirm_ban',None,token+':confirm_ban')
            return self.emit('ban',choice,token+':ban')
        if stage=='leader':
            own=frame.get('remaining',[])
            eligible=frame.get('leader_eligible')
            if eligible is None and self.planner and frame.get('roster_identity_verified') is True:
                eligible=self.planner.leader_candidates(own,frame.get('monster_ids'),arena_only=True)
            eligible=set(eligible or [])
            leader=next((m for m in own if m in eligible),None)
            # A team can have no applicable leader. Only an explicit UI mask
            # authorizes a no-effect captain; never cycle through guessed slots.
            if leader is None:
                leader=next((m for m in own if m in frame.get('leader_selectable',[])),None)
            if leader:
                if frame.get('selected_leader')==leader:return self.emit('confirm_leader',None,token+':confirm_leader')
                return self.emit('leader',leader,token+':leader')
        if stage=='turn':
            if not frame.get('actor_id'):return None
            if self.planner is not None:
                selected=self.data['selection']
                chosen=selected.get('skill_id') if selected and selected['token']==token else None
                decision=catalog_decision(self.planner,frame,chosen)
                if decision is None:return None
                if chosen is None:
                    self.data['selection']={'token':token,'slot':decision.slot,'skill_id':decision.skill_id,'reason':decision.reason}
                    if (decision.slot==1 and frame.get('selected_skill')==1 and decision.target_id is not None
                            and not frame.get('_fallback_from_skill') and not frame.get('force_basic_attack')):
                        # 2026-11-20 21:40 (same rule as challenge/SWC): skill 1 is already
                        # highlighted at turn start; re-selecting it cost ~0.75 s. Aim now.
                        return self.emit('target',decision.target_id,token+':target')
                    if (frame.get('selected_skill')==decision.slot and not frame.get('_fallback_from_skill')
                            and not frame.get('force_basic_attack')):
                        # 2026-11-30 11:02 옥절 74d...: tapping an already selected skill opens its description
                        # tooltip, which hides the target arrows (4 of 9 turns saw 1 enemy and hit it). The
                        # selection is recorded; the next frame aims (or this one, when it already has a target).
                        if decision.target_id is not None:return self.emit('target',decision.target_id,token+':target')
                        return None
                    return self.emit('skill',decision.slot,token+':skill')
                if frame.get('selected_skill')!=selected['slot']:return None
                if decision.target_id is not None:return self.emit('target',decision.target_id,token+':target')
                # Some team-wide heals/buffs still wait for a tap on any ally.
                # The game's current green arrows authorize that final tap;
                # skills which already cast themselves expose no such control.
                skill=self.planner.skills[str(chosen)]
                if skill['target'] in ('self','allies'):
                    masks=frame.get('valid_skill_targets') or {}
                    allowed=masks.get(chosen,masks.get(str(chosen),[]))
                    controls=frame.get('controls',{}).get('target',{})
                    eligible=[u for u in frame.get('allies',[]) if u['id'] in allowed and u['id'] in controls]
                    # 2026-11-20: a self skill has one real (green) arrow over the
                    # caster; the lowest-HP pick could be a bar-derived guess.
                    green=[u for u in eligible if u.get('affinity')=='green']
                    if skill['target']=='self':eligible=green if len(green)==1 else (eligible if len(eligible)==1 else [])
                    elif green:eligible=green
                    if eligible:
                        target=min(eligible,key=lambda u:(u.get('hp',1),u['id']))
                        return self.emit('target',target['id'],token+':target')
                return None

            skill=skill_choice([Skill(**v) for v in frame.get('skills',[])])
            if skill is None:return None
            selected=self.data['selection']
            if not selected or selected['token']!=token:
                self.data['selection']={'token':token,'slot':skill.slot}
                return self.emit('skill',skill.slot,token+':skill')
            if frame.get('selected_skill')!=selected['slot']:return None
            # The selected skill's fresh target indicators take precedence over
            # the previous normal attack arrows (heals can target allies).
            skill=next((Skill(**v) for v in frame.get('skills',[]) if v.get('slot')==selected['slot']),None)
            if skill is None or skill.passive or not skill.verified:return None
            if skill.target in ('self','all'):return None # Resolved by skill click.
            target=target_choice(skill,[Target(**v) for v in frame.get('enemies',[])],[Target(**v) for v in frame.get('allies',[])])
            if target:return self.emit('target',target.id,token+':target')
        if stage=='result':
            if frame.get('result')=='void':
                # Server-voided match (sync failure notice): close only, never settle a result here.
                return self.emit('close_result',None,token+':close')
            if frame.get('result') not in ('victory','defeat','draw'):return None
            if frame.get('wings') is None:
                self.data['deferred_result']={'match_id':match,'result':frame['result']}
            else:self.budget.settle(match,frame.get('wings'),frame.get('result'))
            return self.emit('close_result',None,token+':close')
        return None


class MatchJournal:
    """Local SQLite results, independent of purchase/sale ledgers."""
    def __init__(self,path):
        import sqlite3
        self.db=sqlite3.connect(path,check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS rta_matches (id TEXT PRIMARY KEY, account TEXT NOT NULL, day TEXT NOT NULL, result TEXT NOT NULL, before_wings INTEGER, after_wings INTEGER, source TEXT NOT NULL, ended TEXT NOT NULL)")
        self.db.commit()
    def record(self,match,account,day,result,before,after,source='verified_result',reset_from_day=None):
        from datetime import datetime,timezone
        if account not in {'account1','account2','account3'} or result not in ('victory','defeat','draw'):raise ValueError('invalid_rta_result')
        reset=False
        if reset_from_day:
            from datetime import date
            reset=date.fromisoformat(reset_from_day)<date.fromisoformat(day) and after in (29,30)
            if reset:source='verified_result_after_daily_reset'
        if type(before) is not int or type(after) is not int or (before-after!=1 and not reset) or not 1<=before<=30:raise ValueError('invalid_rta_wings')
        row=(match,account,day,result,before,after,source,datetime.now(timezone.utc).isoformat())
        old=self.db.execute('SELECT account,day,result,before_wings,after_wings,source FROM rta_matches WHERE id=?',(match,)).fetchone()
        if old:
            if old!=row[1:7]:raise ValueError('conflicting_rta_result')
            return False
        self.db.execute('INSERT INTO rta_matches VALUES (?,?,?,?,?,?,?,?)',row);self.db.commit();return True
    def summary(self,day,account='account1'):
        # A match that left all 30 refreshed wings intact used yesterday's wing.
        values=dict(self.db.execute("""
            SELECT result,count(*) FROM rta_matches WHERE account=?
            AND CASE WHEN source='verified_result_after_daily_reset' AND after_wings=30
                THEN date(day,'-1 day') ELSE day END=?
            GROUP BY result
        """,(account,day)).fetchall())
        return {'played':sum(values.values()),'wins':values.get('victory',0),'losses':values.get('defeat',0),'draws':values.get('draw',0)}

    def request_cursor(self):
        return self.db.execute('SELECT coalesce(max(rowid),0) FROM rta_matches').fetchone()[0]

    def request_summary(self,account,after_rowid):
        """A request counts durable results across dates, independently per account."""
        if type(after_rowid) is not int or after_rowid<0:raise ValueError('invalid_rta_request_cursor')
        values=dict(self.db.execute('SELECT result,count(*) FROM rta_matches WHERE account=? AND rowid>? GROUP BY result',
                                   (account,after_rowid)).fetchall())
        return {'played':sum(values.values()),'wins':values.get('victory',0),'losses':values.get('defeat',0),'draws':values.get('draw',0)}


# monster -> (plant skill, detonate skill); bombs blow up by themselves after 2 turns.
BOMB_SKILLS={'15713':(1164,1168)}
BOMB_WINDOW_TURNS=8   # global turns a planted bomb is assumed alive
_BOMBS={}

def _turn_number(frame):
    sid=str(frame.get('stage_id') or '')
    return int(sid.split(':')[1]) if sid.startswith('turn:') and sid.split(':')[1].isdigit() else None

# 2026-12-04 00:4x (user: "풍오라클은 폭탄 달고 3스 안 쓰는 이유가 있는 거니?", 옥절 19d73b98 T5/T6, T10/T11, T17/T18):
# every catalog_decision call recorded the bomb, including the replay skill policy's 'could skill 3 be used?' probe. The
# probe chose skill 3 and erased the bomb, so the real decision a moment later saw no bomb, masked skill 3 and hit with
# skill 1 (3 of 3 bomb turns). Probes now pass record=False, and a detonation only ends the bomb from the NEXT turn on,
# so re-deciding the same turn (selection retry, fallback) still sees it.
def bombs_planted(frame):
    record=_BOMBS.get((frame.get('account'),frame.get('match_id')))
    turn=_turn_number(frame)
    if not record or turn is None:return False
    planted,detonated=record if isinstance(record,tuple) else (record,None)
    if detonated is not None and detonated>=planted and turn>detonated:return False
    return 0<=turn-planted<=BOMB_WINDOW_TURNS

def note_bomb_skill(frame,skill_id,bomb):
    key=(frame.get('account'),frame.get('match_id'));turn=_turn_number(frame)
    if turn is None:return
    record=_BOMBS.get(key)
    planted=(record[0] if isinstance(record,tuple) else record) if record else None
    if skill_id==bomb[0]:_BOMBS[key]=(turn,None)
    elif skill_id==bomb[1] and planted is not None:_BOMBS[key]=(planted,turn)

_SKIP_SEEN=set()
def note_skipped_ready(planner,frame,monster,ready,decision):
    """2026-12-05 (user: "아직도 이런 자잘한 버그들이 많은데 어떻게 전체적으로 개선할건지 ? 특정몬스터의문제가아닌걸로보임"):
    a ready higher skill that loses to skill 1 is logged once per turn with the reason, so a skill the planner can
    never use (라미에라 '제물의 무구': target unknown) shows up in the log / data-runtime/ml/skill-skips.jsonl after
    one turn instead of after a user report. Logging only: never changes the decision."""
    try:
        if decision is None or decision.slot!=1:return
        key=(frame.get('match_id'),frame.get('stage_id'),str(monster))
        if key in _SKIP_SEEN:return
        rows=[]
        for sid,ok in ready.items():
            sk=planner.skills.get(str(sid)) or {}
            if ok is not True or sk.get('slot',1)<=1 or sk.get('passive'):continue
            why=planner.static_block(monster,sid) or ('silenced_or_provoked' if frame.get('silenced') or frame.get('provoked')
                                                       else 'scored_lower_or_no_target')
            rows.append({'skill_id':sid,'slot':sk.get('slot'),'reason':why})
        if not rows:return
        if len(_SKIP_SEEN)>2000:_SKIP_SEEN.clear()
        _SKIP_SEEN.add(key)
        import json as _json,logging as _logging,time as _time
        from pathlib import Path as _Path
        _logging.getLogger('swmanager').info('%s ready skill skipped for skill 1: actor %s %s',
                                              frame.get('account'),monster,['%s/%s:%s'%(r['slot'],r['skill_id'],r['reason']) for r in rows])
        import sys as _sys
        if 'unittest' in _sys.modules:return       # tests must not write the live runtime file
        path=_Path(__file__).resolve().parents[1]/'data-runtime/ml/skill-skips.jsonl'
        with path.open('a',encoding='utf8') as fh:
            fh.write(_json.dumps({'at':_time.time(),'account':frame.get('account'),'match':frame.get('match_id'),
                                  'stage':frame.get('stage_id'),'actor':str(monster),'skipped':rows},ensure_ascii=False)+chr(10))
    except Exception:
        pass

def catalog_decision(planner,frame,only_skill=None,record=True):
    """Bridge verified local UI facts to the offline policy; no image guessing. record=False: a probe ('could this
    skill be used?'), which must not change the per-match bomb record."""
    if frame.get('monster_identity_verified') is not True or frame.get('combat_state_verified') is not True:return None
    from .skill_catalog import UnitState
    actor=frame.get('actor_state');monster=frame.get('actor_com2us_id')
    if not actor or monster is None:return None
    actor=dict(actor)
    if actor.get('hp') is None:
        # Unknown actor HP cannot authorize self-healing or HP-dependent care.
        # It does not prevent an independently verified legal enemy attack.
        actor['hp']=float('nan')
    ready={int(k):v for k,v in frame.get('ready_skills',{}).items() if str(k).isdigit() and (only_skill is None or int(k)==only_skill)
        and (not frame.get('force_basic_attack') or planner.skills.get(str(k),{}).get('slot')==1)}
    targets=frame.get('valid_skill_targets')
    if targets is not None:targets={int(k):set(v) for k,v in targets.items() if str(k).isdigit()}
    bomb=BOMB_SKILLS.get(str(monster))
    if bomb and only_skill is None and ready.get(bomb[1]) and not bombs_planted(frame):
        # 2026-11-20 user rule: wind Oracle (Seara) plants bombs with skill 2 and
        # detonates them with skill 3; without planted bombs skill 3 is not used.
        ready[bomb[1]]=False
    decision=planner.choose(monster,UnitState(**actor),[UnitState(**v) for v in frame.get('allies',[])],
        [UnitState(**v) for v in frame.get('enemies',[])],ready,targets,
        silenced=frame.get('silenced',False),provoked=frame.get('provoked',False),verified_context=frame.get('verified_context'),
        target_context=frame.get('target_context'))
    if bomb and decision is not None and only_skill is None and record:note_bomb_skill(frame,decision.skill_id,bomb)
    if record and only_skill is None:note_skipped_ready(planner,frame,monster,ready,decision)
    return decision
