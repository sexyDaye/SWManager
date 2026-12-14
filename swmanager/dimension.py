"""Account-local Ancient Guardian rotation. Never purchases yellow/red energy.

The policy consumes verified screen facts; the visual adapter supplies coordinates.
No team edit or lower-difficulty fallback is part of this mode.
"""
import logging
import time
from .dungeons import SUPPORTED_DUNGEONS, ABYSS_DUNGEONS
PEEK_SECONDS=600

# 2026-12-11 09:03 account3 (칸다소바, user: "근데 칸다소바 게임화면 확인이 필요하다는데"): an exit that never had a
# batch result to sell (a stale start closed on the preparation screen, red energy short before the start) went
# regions -> close_result -> village -> repeat menu -> world map and waited there for a sale that never comes
# (180 s -> dimension_screen_unverified). These exits leave through the world tab like a verified sale. All accounts.
NO_SALE_EXITS = frozenset({'stale_inflight_on_preparation', 'red_energy_short_before_start'})

REGIONS = {
    'karzhan': ('카르잔', '포효하는 야수의 숲'),
    'ellunia': ('엘루니아', '꿈꾸는 요정의 안식처'),
    'lumel': ('루메르', '강인한 수인의 절벽'),
    'khalderun': ('칼데룬', '적막한 죽음의 폐허'),
    'saccharion': ('세이크리온', '잊혀진 영웅의 고성'),
    'inferath': ('인페라스', '타오르는 지옥의 대지'),
}


def normalize(value):
    value=str(value).replace(' ', '')
    if value in {'전체','순환','all'}:return 'all'
    for key,(name,_) in REGIONS.items():
        if value in {key,name}:return key
    raise ValueError('차원던전 지역을 선택해 주세요.')


def menu(number):
    from .channel_menu import branch
    return branch(f'{number}번 · 차원던전',
        '붉은 에너지를 사용하는 차원던전입니다. 먼저 획득 룬을 보거나, 5단계 전투를 선택하세요.',
        [('획득 룬 조회',f'{number}번 차원 정보 메뉴'),('지역 선택 · 30회',f'{number}번 차원 전투 메뉴'),
         ('차원 관리 중지',f'{number}번 차원 중지'),('뒤로',f'{number}번 전투 메뉴')])

def battle_menu(number,page=0):
    from .channel_menu import region_choices
    # Legacy page-2 commands also show all six regions.
    return region_choices(number)


class DimensionCycle:
    # User policy (2026-11-09): 100+ red energy -> Inferas 30x, repeated until the
    # energy is spent, then back to the saved dungeon. Priority: Arena >
    # dimension > ordinary dungeon (raid included).
    AUTO_START=100
    AUTO_RESUME=5      # one stage-5 run; used only to resume after yielding to Arena
    RUN_COST=5

    def __init__(self,worker):
        self.w=worker
        self.task=worker.store.flag(worker.id,'dimension_task') or {}
        self.last_input=-1e9
        self.last_key=None
        self.attempts=0
        self.request=None

    def track_scan(self,command_id,callback):
        self.request=(command_id,callback)
        self.task['command_id']=command_id;self.save()

    def finish_scan(self):
        from .dimension_drops import Catalog,KINDS
        data=Catalog(self.w.cfg['data_dir']).read()
        complete=sum(all(data.get(k,{}).get(kind,{}).get('verified') for kind in KINDS) for k in REGIONS)
        ticket,self.request=self.request,None
        if ticket:
            ticket[1](ticket[0],'succeeded' if complete==6 else 'failed',
                self.w.name+f': 드롭 정보 수집 종료 · {complete}/6개 지역 확인 · 일반 관리 복귀'+
                ('' if complete==6 else ' · 일부 정보는 확인하지 못해 기존 확인값을 유지합니다.'))

    @property
    def active(self):return bool(self.task.get('enabled'))

    @property
    def exiting(self):return self.active and self.task.get('phase') in {'exit_sale','exit_route'}

    def close_for_darena(self,o):
        """2026-11-19 19:38 account1: a Dimension Arena request arrived while an
        automatic Inferas batch stood on its preparation screen (not started).
        The batch yielded and Dimension Arena had no route out of that screen,
        so both waited. A not-started batch closes its own windows and hands
        over; an automatic one resumes after the arena (red energy 5+).
        Returns a close route, or None to yield (running batch / handed over)."""
        t=self.task;f=o.facts
        if t.get('inflight') or t.get('phase') in {'running','starting'}:return None
        routes={'dimension_preparation':('dimension_cancel_preparation',f.get('cancel_xy')),
                'dimension_list':('dimension_close_list',f.get('close_xy')),
                'dimension_regions':('dimension_close_result',[934,79])}
        route=routes.get(o.state)
        if route and route[1]:return route
        if o.state.startswith('dimension_'):return None
        t.update(enabled=False,phase='exited',exit_reason='dimension_arena_request',finished=time.time())
        if t.get('automatic'):t['resume_after_arena']=True
        self.save()
        logging.getLogger('swmanager').info('%s Inferas not started: closed for the Dimension Arena request (resumes afterwards)',self.w.id)
        return None

    def begin_exit(self,resume_after_arena=False):
        self.task.update(phase='exit_sale',inflight=False,exit_reason='red_energy_exhausted')
        self.task.pop('reward_intent',None)
        if resume_after_arena:self.task['resume_after_arena']=True
        else:self.task.pop('resume_after_arena',None)
        self.save()

    def arena_first(self,o=None,now=None):
        """Arena has priority over an automatic dimension batch."""
        w=self.w;a=w.arena_cycle
        if not w.cfg.get('arena_rivals_enabled',False):return False
        tower=getattr(w,'tower_cycle',None)
        if tower is not None and tower.active and tower.task.get('suspended_by')!='arena':
            # 2026-12-09 20:58 훈익: a finished batch during the Trial exited for 'arena_priority', but
            # Arena does not run while the Trial owns the screen (engine), and the automatic
            # batch restarts only from the village, so red energy (452) sat idle. Repeat instead.
            return False
        if a.phase in {'probe','drain'}:return True
        now=time.monotonic() if now is None else now
        if now<getattr(a,'rivals_retry_after',0):return False
        wings=(o.facts.get('wings') if o is not None else None)
        if type(wings) is not int:wings=(getattr(a,'wings_snapshot',None) or {}).get('count')
        return (type(wings) is int and a.should_drain(wings)) or (o is None and now>=getattr(a,'next_probe',1e18))

    def save(self):self.w.store.flag(self.w.id,'dimension_task',self.task)

    def batch_over(self,now=None):
        """A started batch that has certainly ended: its last red-energy reading allows
        at most red//RUN_COST more runs, and (runs + 1) x 3 min have passed since. No
        reading -> not over (the caller keeps waiting). 2026-12-02 23:15, all accounts."""
        t=self.task;red=t.get('red_energy');at=t.get('energy_updated')
        if not self.active or self.exiting or t.get('phase')!='running':return False
        if type(red) is not int or not isinstance(at,(int,float)) or at<=0:return False
        now=time.time() if now is None else now
        return now-at>=(red//self.RUN_COST+1)*180

    def red_short(self,f):
        """Verified red energy below one stage-5 run (current frame, else a home
        reading from the last 15 minutes)."""
        t=self.task;red=f.get('red_energy')
        if type(red) is not int and type(t.get('red_energy')) is int and time.time()-t.get('energy_updated',0)<=900:
            red=t['red_energy']
        return type(red) is int and red<self.RUN_COST

    def short_exit(self,reason):
        # 2026-11-26 19:08 account2: after a pause the batch reopened Inferas with
        # 3 red energy; the stage button raised '차원홀 에너지가 부족합니다. 지금 바로
        # 충전하시겠습니까?' User: never charge, answer 아니오 and close.
        self.begin_exit();self.task['exit_reason']=reason;self.save()
        logging.getLogger('swmanager').info('%s Inferas not started: red energy %s below %d (%s)',
                                            self.w.id,self.task.get('red_energy'),self.RUN_COST,reason)

    @staticmethod
    def charge_prompt(o):
        """A plain 예/아니오 dialog (not the sale question) on an unrecognized frame."""
        e=o.evidence or {}
        def score(k):
            try:return float(e.get(k) or 0)
            except (TypeError,ValueError):return 0.0
        return o.state=='unknown' and score('sale_yes')>=.99 and score('sale_no')>=.99 and score('sale_question')<.98

    def consider_auto(self,o,now):
        if o.state!='dungeon_home':return False
        w=self.w;value=o.facts.get('red_energy')
        if o.state=='dungeon_home' and type(value) is int:
            previous=w.store.flag(w.id,'red_energy_snapshot') or {}
            if previous.get('value')!=value or time.time()-previous.get('updated',0)>60:
                w.store.flag(w.id,'red_energy_snapshot',{'value':value,'updated':time.time()})
        if not self.auto_ready(o):return False
        # Arena first: a home frame with 5+ wings (or an Arena phase) is Arena's turn.
        if self.arena_first(o,now):return False
        if w.arena_cycle.phase=='return':w.arena_cycle.set_phase('')  # Arena found nothing to drain.
        # 2026-12-09 design 36: a game account may farm another region (훈익: karzhan, top of the list).
        region=(getattr(w,'account',None) or {}).get('dimension_auto_region') or 'inferath'
        if region not in REGIONS:region='inferath'
        if w.remote_ticket:w.finish_remote('cancelled',w.name+f': 붉은 에너지 {value} · {REGIONS[region][0]} 우선 진행')
        w.activity.request('dimension-auto-'+w.id,'dimension:'+region,lambda *args:None)
        w.activity.task['dimension_auto']=True;w.activity.save()
        return True

    def auto_ready(self,o):
        """Red energy on this verified home frame calls for the automatic Inferas batch."""
        w=self.w;value=o.facts.get('red_energy')
        if (self.active or w.activity.active or w.paused.is_set() or w.emergency.is_set()
                or w.stop.is_set() or w.store.flag(w.id,'manual_pause') or w.cfg['mode']!='live'
                or w.operation or w.store.unresolved(w.id) or (w.remote_ticket and not w.remote_ticket.get('initial'))
                or w.store.flag(w.id,'dungeon_change_pending') or w.tower_cycle.active):return False
        from .identity_rotation import user_switch_pending
        if user_switch_pending(w):return False   # 2026-12-14 16:13 희옥: the user's account switch goes first
        choice=w.store.flag(w.id,'user_dungeon_priority') or {}
        if time.time()<choice.get('until',0):
            # The user's chosen dungeon batch runs first, whatever the red energy.
            return False
        world=getattr(w,'world_cycle',None);wt=getattr(world,'task',None) or {}
        if world is not None and (wt.get('enabled') or wt.get('start_requested') or wt.get('dungeon_service')):
            # User 2026-11-10: World Arena outranks automatic Inferas. An active or
            # requested World Arena batch keeps the account for World Arena.
            return False
        resume=bool(self.task.get('automatic') and self.task.get('resume_after_arena'))
        threshold=self.AUTO_RESUME if resume else self.AUTO_START
        return o.state=='dungeon_home' and type(value) is int and value>=threshold and w.streak>=2

    def start(self,target):
        target=normalize(target)
        if self.w.operation or self.w.store.unresolved(self.w.id):
            raise ValueError('미확인 구매·판매를 먼저 확인해 주세요.')
        if self.active:raise ValueError('차원 순환이 진행 중입니다. 중지 후 지역을 변경해 주세요.')
        self.task={'enabled':True,'regions':list(REGIONS) if target=='all' else [target],
                   'index':0,'phase':'navigate','completed':{},'skipped':{},'started':time.time(),
                   'loop':target=='all','passes':0}
        self.w.arena_cycle.set_phase('')
        self.w.expected=None
        self.save()

    def current(self):return self.task['regions'][self.task['index']]

    def advance(self,locked=False):
        key=self.current()
        self.task['skipped' if locked else 'completed'][key]='5단계 잠김' if locked else 30
        index=self.task['index']+1
        if index>=len(self.task['regions']):
            if self.task.get('loop') and self.task['completed']:
                self.task.update(index=0,phase='navigate',passes=self.task.get('passes',0)+1)
                self.task['last_pass']={'completed':dict(self.task['completed']),'skipped':dict(self.task['skipped'])}
                self.task['completed']={};self.task['skipped']={}
            else:self.task.update(enabled=False,phase='complete',finished=time.time())
        else:self.task.update(index=index,phase='navigate')
        self.task.pop('drops_done_for_entry',None);self.task.pop('drop_probe',None)
        self.task.pop('inflight',None);self.task.pop('count',None);self.save()

    UNTITLED_PREP_SECONDS=300

    def untitled_preparation(self,f,key):
        """Facts of a preparation screen whose title is covered, when this cycle itself opened it: a 5-stage tap on
        the verified list of `key` within UNTITLED_PREP_SECONDS. Else None (2026-12-10 16:03 account2 chat ticker)."""
        chose=self.task.get('chose_five') or {}
        if (not f.get('preparation_untitled') or chose.get('region')!=key
                or time.time()-chose.get('at',0)>self.UNTITLED_PREP_SECONDS):return None
        out={k:v for k,v in f.items() if k not in {'preparation_untitled','repeat_thirty'}}
        out.update(region=key,stage=5,red_cost=5,start_xy=[869,424],repeat_xy=[791,357],cancel_xy=[870,515])
        if f.get('repeat_thirty'):out['repeat']=30
        return out

    def decide(self,o):
        """Return one verified nonfinancial action, or wait. No inferred clears."""
        s,f=o.state,o.facts;t=self.task
        if not self.active:return None
        key=self.current()
        if s=='dimension_observing' and f.get('preparation_untitled'):
            if self.exiting:return 'dimension_cancel_preparation',f.get('cancel_xy')
            known=self.untitled_preparation(f,key)
            if known is not None and known.get('repeat')==30:s,f='dimension_preparation',known
        if s not in {'dimension_preparation','dimension_observing'} and t.get('prep_inflight_since'):
            t.pop('prep_inflight_since',None);self.save()   # 12-02: preparation-with-stale-start timer
        if (type(f.get('red_energy')) is int and
                (t.get('red_energy')!=f['red_energy'] or time.time()-t.get('energy_updated',0)>=60)):
            t.update(red_energy=f['red_energy'],energy_updated=time.time());self.save()
        if t.get('phase')=='energy_wait':
            # Migrate existing depleted batches too; do not wait for 150 energy.
            self.begin_exit()
        if self.exiting:
            if s=='dimension_rewards_pending':return 'dimension_cancel_rewards',f.get('cancel_xy')
            if s=='dimension_preparation':return 'dimension_cancel_preparation',f.get('cancel_xy')
            if s=='dimension_list':return 'dimension_close_list',f.get('close_xy')
            no_sale=t.get('exit_reason') in NO_SALE_EXITS
            if s=='dimension_regions':
                if t.get('sale_verified') or no_sale:return 'dimension_world_tab',[713,131]
                return 'dimension_close_result',[934,79]
            if (s in {'running','finished','sold'} and not f.get('dimension_sale_context')
                    and f.get('battle_supported') is True and f.get('dungeon') in SUPPORTED_DUNGEONS):
                # 2026-11-10 account2: the exit opened the repeat menu, which shows
                # the normal dungeon (running or its 30/30 result), not the world
                # map; the exit waited 180 s and paused. That battle is the goal.
                t.update(enabled=False,phase='exited',finished=time.time(),normal_dungeon_restored=f.get('dungeon'))
                self.save();self.w.expected=None
                return None
            if s=='dungeon_home':
                if f.get('menu')=='repeat':return 'dimension_open_repeat',self.point('open_repeat')
                if f.get('facility_button'):return 'dimension_select_facility',f['facility_button']
                if f.get('battle_button'):return 'dimension_open_active',f['battle_button']
                return None
            if s=='dungeon_world' and (t.get('sale_verified') or no_sale):
                t.update(enabled=False,phase='exited',finished=time.time());self.save()
                if t.get('inspect_only'):self.finish_scan()
                self.w.expected=None
                self.w.arena_cycle.set_phase('')
                self.w.arena_cycle.next_probe=0
                self.w.store.flag(self.w.id,'arena_next_probe',0)
                return None
            if s in {'finished','sold'} and f.get('dimension_sale_context'):
                if self.w.expected=={'finished_no_sale'} and not self.w.operation and not self.w.store.unresolved(self.w.id):
                    t.update(phase='exit_route',sale_verified=True);self.save()
                    return 'dimension_select_dungeon',f.get('select_xy')
            return None
        if t.get('inspect_only') and s=='dimension_preparation':
            return 'dimension_cancel_preparation',f.get('cancel_xy')
        from .dimension_drops import probe
        owns,route=probe(self,o)
        if owns:return route
        if s=='dungeon_home':
            if f.get('menu')=='repeat':return 'dimension_open_repeat',self.point('open_repeat')
            if f.get('facility_button'):return 'dimension_select_facility',f['facility_button']
            if f.get('battle_button'):return 'dimension_open_active',f['battle_button']
            return None
        if s=='dungeon_world':return 'dimension_tab',[876,131]
        if s=='dimension_regions':
            points=f.get('regions',{})
            if key in points:return 'dimension_choose_region',points[key]
            order=list(REGIONS);visible=[order.index(k) for k in points if k in order]
            direction=-1 if visible and order.index(key)<min(visible) else 1
            return 'dimension_scroll_regions',[812,340,direction]
        if s=='dimension_list':
            if f.get('region')!=key:return 'dimension_close_list',f.get('close_xy')
            if not f.get('guardian_selected'):return 'dimension_choose_guardian',f.get('guardian_xy')
            if t.get('inspect_only') and t.get('drops_done_for_entry')==key:
                if t['index']+1<len(t['regions']):
                    t['index']+=1;t.pop('drops_done_for_entry',None)
                else:t.update(phase='exit_route',sale_verified=True,exit_reason='drop_scan_complete')
                self.save();return 'dimension_close_list',f.get('close_xy')
            if f.get('stage')!=5:return 'dimension_scroll_stages',[700,370,1]
            if f.get('locked') is True:
                self.advance(locked=True)
                return 'dimension_close_list',f.get('close_xy')
            if f.get('unlocked') is True and f.get('red_cost')==5:
                if not t.get('inspect_only') and self.red_short(f):
                    self.short_exit('red_energy_short_before_start')
                    return 'dimension_close_list',f.get('close_xy')
                t['chose_five']={'region':key,'at':time.time()};self.save()
                return 'dimension_choose_five',f.get('start_xy')
            return None
        if s=='dimension_preparation':
            if f.get('region')!=key or f.get('stage')!=5 or f.get('red_cost')!=5:
                raise ValueError('dimension_target_unverified')
            if f.get('repeat')!=30:
                # Each tap toggles the box: one tap, then wait for the screen.
                return ('dimension_set_thirty',f.get('repeat_xy')) if getattr(self.w,'repeat_box_ready',lambda:True)() else None
            if t.get('inflight'):
                # 2026-12-02 21:27 다에: a batch ended (red energy 7 left) while its window was hidden; the reopen
                # reached this screen with inflight still set from that batch and waited here 40+ min. The
                # preparation screen means no batch is running: once our last start tap is 3+ min old, close it and
                # exit (no new start; the task starts again at red energy 100+). All accounts.
                now=time.time()
                if not t.get('prep_inflight_since'):t['prep_inflight_since']=now;self.save()
                if now-max(t.get('start_tap_at',0),t['prep_inflight_since'])<180:
                    return None # Unknown start outcome: observe, do not resend.
                t['inflight']=False;t.pop('prep_inflight_since',None)
                self.begin_exit();t['exit_reason']='stale_inflight_on_preparation';self.save()
                logging.getLogger('swmanager').info('%s Inferas preparation with a stale start: closed (no new start)',self.w.id)
                return 'dimension_cancel_preparation',f.get('cancel_xy')
            if not t.get('inspect_only') and self.red_short(f):
                self.short_exit('red_energy_short_before_start')
                return 'dimension_cancel_preparation',f.get('cancel_xy')
            return 'dimension_start',f.get('start_xy')
        if s=='dimension_running':
            if f.get('region')!=key or f.get('stage')!=5:raise ValueError('dimension_target_unverified')
            before=dict(t)
            t.update(phase='running',inflight=True)
            if type(f.get('count')) is int and 0<=f['count']<=30:t['count']=f['count']
            # 2026-11-11 account2: the open Inferas window hid the village for the
            # whole batch, so a finished exploration (left-edge notice) waited.
            # Every 10 minutes the window is hidden (the batch keeps running);
            # the village frame lets exploration claim, then this reopens it.
            now=time.time()
            arena=self.w.arena_cycle
            if now>=t.get('peek_at',0) or (arena.request and not arena.request.get('returning') and not arena.phase):
                if t!=before:self.save()
                return 'dimension_peek_home',[934,79]
            if t!=before:self.save()
            return None
        if s=='dimension_defeat':
            if f.get('region')==key and f.get('failure_verified'):
                t.update(phase='retry',inflight=False);self.save()
                return 'dimension_retry',f.get('retry_xy')
            return None
        if s=='dimension_shortage':
            # Keep the batch and region. A shortage is not a completed batch.
            self.begin_exit()
            return 'dimension_close_shortage',f.get('close_xy')
        if s=='dimension_rewards_pending':
            if t.get('reward_intent')=='next':return 'dimension_keep_rewards',f.get('continue_xy')
            if t.get('reward_intent') not in {'next','retry'} or t.get('phase')=='energy_wait' or t.get('red_energy',0)<5:
                self.begin_exit()
                return 'dimension_cancel_rewards',f.get('cancel_xy')
            return 'dimension_keep_rewards',f.get('continue_xy')
        if s=='dimension_finished':
            if f.get('region')!=key and not (t.get('phase')=='navigate' and t.get('reward_intent')=='next'):
                raise ValueError('dimension_target_unverified')
            if type(f.get('count')) is int and 0<=f['count']<=30:t['count']=f['count']
            if f.get('energy_shortage_verified') or (type(f.get('red_energy')) is int and f['red_energy']<5):
                # A verified full clear may still be recorded; a partial never is.
                if f.get('complete_verified') and f.get('count')==30:t['completed'][key]=30
                self.begin_exit();return None
            if f.get('region')!=key and t.get('phase') in {'navigate','energy_wait'} and t.get('reward_intent')=='next':
                return 'dimension_select_dungeon',f.get('select_xy')
            if f.get('region')!=key or f.get('stage')!=5:raise ValueError('dimension_target_unverified')
            if f.get('complete_verified') and f.get('count')==30 and t.get('automatic'):
                if t.get('inflight'):  # Count each finished batch once, not per frame.
                    t['completed'][key]=t['completed'].get(key,0)+30;t['inflight']=False;self.save()
                red=f.get('red_energy') if type(f.get('red_energy')) is int else t.get('red_energy')
                if self.arena_first():
                    # Settle and leave; Arena runs, then the batch resumes from home.
                    self.begin_exit(resume_after_arena=type(red) is not int or red>=self.RUN_COST)
                    t['exit_reason']='arena_priority';self.save();return None
                if f.get('retry_verified') and f.get('again_xy') and (type(red) is not int or red>=self.RUN_COST):
                    t['reward_intent']='retry';self.save()
                    return 'dimension_again',f.get('again_xy')
                self.begin_exit();t['exit_reason']='automatic_energy_spent';self.save();return None
            if f.get('complete_verified') and f.get('count')==30:
                if not t.get('loop') and len(t['regions'])==1:
                    t['completed'][key]=30
                    self.begin_exit();t['exit_reason']='selected_batch_complete';self.save();return None
                self.advance()
                if not self.active:return None
                t['reward_intent']='next';self.save()
                return 'dimension_select_dungeon',f.get('select_xy')
            if f.get('retry_verified'):
                t['inflight']=False;t['reward_intent']='retry';self.save()
                return 'dimension_again',f.get('again_xy')
            return None
        return None

    def point(self,name):
        p=self.w.rec.profile;xy=p.get('actions',{}).get(name)
        return [round(xy[i]*(1000,562)[i]/p['size'][i]) for i in range(2)] if xy else None

    def tick(self,o,now):
        if not self.active:
            w=self.w;f=o.facts;t=self.task;key=f.get('region')
            # A previously owned automatic batch can remain on its rewards
            # screen after its exit flag was saved. Restore only its audited
            # settlement path; never start another red-energy batch here.
            if (o.state=='dimension_finished' and t.get('phase') in {'exited','background_for_world_arena'}
                    and (t.get('automatic') or t.get('phase')=='background_for_world_arena')
                    and key in t.get('regions',[])
                    and f.get('stage')==5
                    and ((f.get('complete_verified') is True and f.get('count')==30)
                         or (t.get('phase')=='background_for_world_arena'
                             and (f.get('complete_verified') is True or f.get('energy_shortage_verified') is True
                                  or t.get('user_stopped'))))
                    and not w.paused.is_set() and not w.emergency.is_set() and not w.stop.is_set()
                    and not w.store.flag(w.id,'manual_pause') and (not w.activity.active or t.get('user_stopped'))
                    and (not w.remote_ticket or t.get('user_stopped') or w.remote_ticket.get('initial'))
                    and not w.operation and not w.store.unresolved(w.id)):
                # 2026-11-13 accounts 1/3: the Inferas batch left running for World
                # Arena ended (red energy short) while away. Back home the automatic
                # dungeon return ('initial' ticket) opened this result window and
                # then waited on it for good. The settlement owns the window; its
                # exit route already returns to the selected dungeon.
                if w.remote_ticket and w.remote_ticket.get('initial'):
                    w.finish_remote('cancelled','차원 결과 정산 후 던전 복귀')
                t.update(enabled=True,sale_verified=False);self.begin_exit()
                t['exit_reason']='completed_exit_recovery';self.save();w.expected=None
            else:return False
        w=self.w
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return True
        darena=getattr(w,'dimension_arena',None);forced=None
        if darena and darena.active and not self.exiting and darena.task.get('phase')!='return_dimension':
            forced=self.close_for_darena(o)
            if not forced:
                # The batch runs in-game while its window is folded. Do not reopen
                # it over the requested arena or spend an Inferas unknown timer.
                if self.task.pop('unknown_since',None) is not None:self.save()
                return False
        if o.state.startswith('dimension_') and o.state!='dimension_observing':self.task.pop('unknown_since',None)
        sale_states={'finished','sold','sell_select','sell_confirm','sale_warning'}
        unresolved=w.store.unresolved(w.id)
        if w.operation or unresolved:
            return not (self.exiting and o.state in sale_states and w.operation
                        and all(row[1]=='sale' for row in unresolved))
        if (self.exiting and o.state=='restart' and o.facts.get('dungeon') in ABYSS_DUNGEONS
                and o.facts.get('difficulty')=='hard' and str(o.facts.get('repeat'))=='30'):
            # An audited ordinary reward batch has already returned to its own
            # preparation. A stale dimension exit must not own this new mode.
            if w.streak<w.cfg['stable_frames']:return True
            fresh=w.rec.recognize(w.device.capture())
            if (fresh.state,fresh.facts)!=(o.state,o.facts):return True
            if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return True
            self.task.update(enabled=False,phase='exited',finished=time.time(),normal_dungeon_restored=o.facts['dungeon'])
            self.save();return False
        if o.state in {'macro_test','crystal_shortage'}:
            w.pause(o.state);return True
        # The old energy/arena paths must never consume a dimension frame.
        if o.state=='dungeon_promotion':return False
        if o.state=='dungeon_return':
            action=o.facts.get('action')
            route=('dimension_'+action,self.point(action)) if action else None
        elif o.state=='dungeon_other_energy_notice':
            self.begin_exit()
            route=('dimension_close_shortage',o.facts.get('arena_xy'))
        else:
            a=w.arena_cycle
            if (not self.exiting and o.state=='dungeon_home' and not self.task.get('inspect_only')
                    and not a.request and not a.phase and self.arena_first(o)):
                # 2026-11-19 19:10 account1: the 10-minute check reached the village
                # with 7 wings and reopened Inferas. Priority is Arena > dimension:
                # hand the village to an automatic Arena drain (same route as an
                # Arena request during Inferas); the batch keeps running meanwhile.
                try:
                    a.start_request('auto-arena-'+w.id+'-'+str(int(time.time())),lambda *args:None)
                    logging.getLogger('swmanager').info('%s arena first during Inferas: wings %s -> drain, batch keeps running',
                                                        w.id,o.facts.get('wings'))
                except ValueError:pass
            if not self.exiting and (a.request or a.phase in {'probe','drain','return'}):
                # User 2026-11-13: an Arena request during Inferas. Arena screens
                # and the village belong to the Arena until it is done; the batch
                # keeps running and its window is reopened afterwards.
                if o.state=='dimension_running' and a.request and a.request.get('returning') and not a.phase:
                    a.finish_request('succeeded','아레나 날개 소모 완료 · 인페라스 이어서 진행')
                elif not o.state.startswith('dimension_'):
                    self.task.pop('unknown_since',None)
                    return False
            route=forced
            recent=getattr(self,'last_start_tap',None) and time.time()-self.last_start_tap<=120
            if route is None and self.charge_prompt(o) and (recent or self.task.get('phase') in {'navigate','starting','retry'}):
                self.task.update(inflight=False);self.short_exit('red_energy_charge_prompt_declined')
                self.last_start_tap=None
                route=('dimension_decline_charge',[586,340])
            route=route or self.decide(o)
        if route is None:
            if not self.active:return False
            if self.exiting and o.state in sale_states:return False # Shared audited sale engine.
            if o.state in sale_states and self.batch_over():
                # 2026-12-02 23:05 다에: the Inferas batch had long ended (red 5 = one run at
                # 22:21) but the task stayed 'running'. After a restart the ordinary dragon
                # reward (sell_select, opened by an Arena drain the restart dropped) had no
                # owner and the account paused. No trade is in flight here (checked above):
                # settle it through the same exit as a finished batch.
                self.begin_exit();self.task['exit_reason']='normal_reward_after_batch'
                self.task.pop('unknown_since',None);self.save()
                logging.getLogger('swmanager').info('%s Inferas batch over (red %s read %.0f min ago); %s goes to the shared sale engine',
                                                    w.id,self.task.get('red_energy'),(time.time()-self.task.get('energy_updated',0))/60,o.state)
                return False
            if not o.state.startswith('dimension_') or o.state=='dimension_observing':
                now_wall=time.time()
                # 2026-12-02 23:05 다에: the timer started before a pause (and a restart) and
                # paused the account 1 s after the resume. Time away from the screen
                # (paused, restarted, folded) is not 'observing an unknown screen'.
                if now_wall-self.task.get('unknown_seen',0)>60:self.task.pop('unknown_since',None)
                self.task['unknown_seen']=now_wall
                self.task.setdefault('unknown_since',now_wall)
                if now_wall-self.task['unknown_since']>180:w.pause('dimension_screen_unverified')
            else:self.task.pop('unknown_since',None)
            return True
        name,point=route
        if not point:return True
        # Recognized navigation is progress too. A prior loading/unknown frame
        # must not consume the next screen's entire observation budget.
        if self.task.pop('unknown_since',None) is not None:self.save()
        token=(o.state,name,repr(o.facts))
        if token!=self.last_key:self.last_key=token;self.attempts=0
        if now-self.last_input<5:return True
        if self.attempts>=3:w.pause('dimension_transition_unverified');return True
        if name.startswith('dimension_scroll'):
            if not hasattr(w.device,'scroll'):w.pause('dimension_scroll_unavailable');return True
            fresh_image=w.device.capture();fresh=w.rec.recognize(fresh_image)
            same=(fresh.state,fresh.facts)==(o.state,o.facts)
            if o.state==fresh.state=='dimension_regions':
                a=o.facts.get('regions',{});b=fresh.facts.get('regions',{})
                same=bool(a and a.keys()==b.keys() and all(max(abs(x-y) for x,y in zip(a[k],b[k]))<=6 for k in a))
            if not same:return True
            if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return True
            w.device.scroll([round(point[i]*fresh_image.size[i]/(1000,562)[i]) for i in range(2)],point[2])
            sent=True
        else:
            if name=='dimension_start':
                self.task.update(inflight=True,phase='starting',start_tap_at=time.time());self.task.pop('count',None);self.save()
            sent=w.arena_cycle.tap(o,name,point,now)
            if name=='dimension_start' and not sent:
                self.task.update(inflight=False,phase='navigate');self.save()
        if sent:
            if hasattr(w.device,'park_pointer'):w.device.park_pointer()
            self.last_input=now;self.attempts+=1
            if name in {'dimension_choose_five','dimension_start'}:self.last_start_tap=time.time()
            if name=='dimension_start':self.task.update(inflight=True,phase='starting')
            if name=='dimension_peek_home':
                self.task['peek_at']=time.time()+PEEK_SECONDS
                logging.getLogger('swmanager').info('%s dimension window hidden to check the village (batch keeps running)',w.id)
            self.save()
        return True


class DimensionVision:
    """Shared screen anchors plus independent local Korean title consensus."""
    def __init__(self,directory):
        from pathlib import Path
        from PIL import Image
        import numpy as np
        from .tower_text import TowerText
        from .tower_failure import FailureVision
        root=Path(directory)/'templates/dimension'
        self.templates={p.stem:np.asarray(Image.open(p).convert('RGB'),dtype=np.float32) for p in root.glob('*.png')}
        self.text=TowerText()
        self.failure=FailureVision(dimension=True);self.enabled=False

    def home_resources(self,image,im,bank):
        red_verified=any(self.locate(im,k,(828,32,886,86),.94) for k in self.templates if k.startswith('home_red_icon'))
        yellow_verified=any(self.locate(im,k,(828,0,886,48),.94) for k in self.templates if k.startswith('home_yellow_icon'))
        if not (red_verified or yellow_verified):
            # Regeneration timers (01:29/03:07) can cover both icons (.86-.87,
            # account1 22:34). The caller already verified the village; accept
            # only when both ratios read cleanly from the local glyph bank.
            if not bank:return {}
            from .numeric import read_energy
            values={key:read_energy(image.crop([round(v*image.size[i%2]/(1000,562)[i%2]) for i,v in enumerate(box)]),bank)
                    for key,box in (('red_energy',(874,42,989,80)),('energy',(874,5,989,39)))}
            return values if None not in values.values() else {}
        result={}
        for key,box in (('red_energy',(874,42,989,80)),('energy',(874,5,989,39))):
            if key=='red_energy' and not red_verified:continue
            if key=='energy' and not (yellow_verified or red_verified):continue
            # 2026-11-09: account1 sat on home only for 2-5 s arena peeks; the
            # async Windows OCR never finished/agreed, so 102 red energy was
            # never seen and dimension auto never started. The local glyph
            # bank reads full-size ratios instantly; OCR remains the fallback.
            if bank:
                from .numeric import read_energy
                native=image.crop([round(v*image.size[i%2]/(1000,562)[i%2]) for i,v in enumerate(box)])
                value=read_energy(native,bank)
                if value is not None:
                    result[key]=value;continue
            result.update(self.text.facts(image,im,box,'home_red_energy' if key=='red_energy' else 'home_yellow_energy'))
        return result

    def locate(self,im,name,box,threshold=.965):
        import cv2,numpy as np
        for variant in self.templates:
            if variant.startswith(name+'__'):
                point=self.locate(im,variant,box,threshold)
                if point:return point
        if name not in self.templates:return None
        x0,y0,x1,y1=box
        scene=np.asarray(im.crop(box),dtype=np.float32);needle=self.templates[name];h,w=needle.shape[:2]
        if scene.shape[0]<h or scene.shape[1]<w:return None
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,needle,cv2.TM_SQDIFF))
        actual=scene[y:y+h,x:x+w]
        score=1-float(np.mean(abs(actual-needle)))/255
        if threshold-.035<=score<threshold:
            score=max(score,1-float(np.mean(abs(cv2.GaussianBlur(actual,(3,3),0)-cv2.GaussianBlur(needle,(3,3),0))))/255)
        if score<threshold:return None
        return [x0+x+w//2,y0+y+h//2]

    def facts(self,image,im,signals=None,matches=None):
        if not self.templates:return {}
        signals=signals or {};matches=matches or []
        if (self.locate(im,'set_close',(669,54,727,112),.96)
                and self.locate(im,'set_frame',(277,54,328,114),.95)):
            five=self.locate(im,'set_option_five',(352,331,443,384),.96)
            if five and self.locate(im,'set_option_four',(353,282,443,335),.96):
                result={'state':'dimension_drop_stage_options','five_xy':five}
                if self.locate(im,'set_option_five__selected',(352,331,443,384),.975):
                    result.update(stage=5,close_options_xy=[449,109])
                return result
            if not (self.locate(im,'set_stage_five',(315,83,484,133),.96)
                    and self.locate(im,'set_digit_five',(345,94,389,125),.975)):
                if self.locate(im,'set_selector',(311,82,455,110),.96):
                    return {'state':'dimension_drop_sets','selector_xy':[449,109],'close_xy':[698,83]}
                return {}
            data=self.text.facts(image,im,(315,90,686,481),'dimension_set_labels')
            return {'state':'dimension_drop_sets','close_xy':[698,83],'stage':5,**data,
                    'source':'local-original-normalized-consensus'}
        if (self.locate(im,'drops_rune',(305,101,404,147),.95)
                and self.locate(im,'drops_gem',(305,232,422,277),.95)
                and self.locate(im,'drops_grind',(305,343,454,387),.95)
                and self.locate(im,'drops_dot',(640,239,686,274),.95)):
            return {'state':'dimension_drops','close_xy':[705,76],
                    'items':{key:[662,y] for key,y in (('rune',123),('gem',253),('grind',365))}}
        if (self.enabled and self.locate(im,'rewards_pending_text',(325,175,677,259))
                and self.locate(im,'rewards_pending_yes',(373,312,454,369))
                and self.locate(im,'rewards_pending_no',(535,312,644,369))):
            return {'state':'dimension_rewards_pending','cancel_xy':[588,340],'continue_xy':[413,340]}
        if self.enabled and (not matches or matches==['battle_failed']):
            defeat=self.failure.facts(image,im)
            if defeat:return defeat
        shortage_result=self.locate(im,'shortage_result_text',(94,387,574,427),.97)
        if ((set(matches)&{'running','finished','sold'} or shortage_result) and self.locate(im,'red_energy',(435,110,481,155))
                and self.locate(im,'repeat_label',(70,55,190,98))):
            headers=[key for key in REGIONS if self.locate(im,'repeat_'+key,(200,55,500,99),.97)]
            title=({'region':headers[0],'stage':5} if len(headers)==1 else
                   self.text.facts(image,im,(210,59,490,95),'dimension_title'))
            if not title:return {'state':'dimension_observing'}
            state='dimension_finished' if shortage_result else 'dimension_running' if 'running' in matches else 'dimension_finished' if set(matches)&{'finished','sold'} else 'dimension_observing'
            result={'state':state,**title}
            if state=='dimension_finished':
                result.update(complete_verified=signals.get('finish_complete') is True,
                              energy_shortage_verified=bool(signals.get('finish_energy_shortage') is True or shortage_result),
                              retry_verified=signals.get('again_button') is True,
                              select_xy=[133,485],again_xy=[534,485])
            return result
        if self.locate(im,'list_rank',(490,90,620,140)):
            headers=[key for key in REGIONS if self.locate(im,'header_'+key,(400,30,603,80),.975)]
            if not headers and not self.locate(im,'drop_button',(745,86,892,146),.95):return {}
            title=({'region':headers[0]} if len(headers)==1 else
                   self.text.facts(image,im,(410,31,590,76),'dimension_region'))
            result={'state':'dimension_observing'}
            if not title:return {}
            result.update(state='dimension_list',**title,close_xy=[899,51],guardian_xy=[249,210],
                          guardian_selected=bool(self.locate(im,'guardian_selected',(370,140,405,250))))
            if self.locate(im,'drop_button',(745,86,892,146),.95):result['drop_xy']=[820,116]
            point=self.locate(im,'five_open',(520,150,675,530)) or self.locate(im,'five_locked',(520,150,675,530))
            if point:
                result['stage']=5
                y=point[1]
                result['locked']=bool(self.locate(im,'lock',(790,max(140,y-35),873,min(535,y+60)),.95))
                cost=self.locate(im,'cost_five',(790,max(140,y-25),876,min(535,y+40)),.95)
                result['unlocked']=bool(cost and not result['locked'])
                if cost:result.update(red_cost=5,start_xy=[830,cost[1]+25])
            return result
        if self.locate(im,'tab_active',(795,103,956,158)) and (self.locate(im,'select_prompt',(155,275,515,325)) or self.locate(im,'select_prompt_window',(155,275,515,325))):
            regions={key:point for key in REGIONS if (point:=self.locate(im,'region_'+key,(755,160,939,523),.96))}
            return {'state':'dimension_regions','regions':regions,'scroll_direction':-1 if 'karzhan' not in regions else 1}
        # prep_cancel scored .960-.965 on account2's Inferas screen (2026-11-09); VS,
        # cost and title still have to match below.
        if self.locate(im,'vs',(453,158,543,230)) and self.locate(im,'prep_cancel',(790,490,953,544),.95):
            cost=self.locate(im,'red_five_thirty',(800,386,935,435))
            leading=self.locate(im,'red_cost_five',(805,387,879,437))
            if not cost and not leading:return {}
            headers=[key for key in REGIONS if self.locate(im,'prep_'+key,(330,0,680,40),.975)]
            title=({'region':headers[0],'stage':5} if len(headers)==1 else
                   self.text.facts(image,im,(330,0,680,37),'dimension_title'))
            thirty=self.locate(im,'repeat_thirty',(800,340,960,382))
            if not title:
                # 2026-12-10 16:03 account2: the chat ticker covered the stage title for 3 minutes (prep templates
                # .80-.87, OCR empty) and the batch paused unverified. Report the untitled preparation; the cycle
                # names its region only from its own verified list tap (DimensionCycle.untitled_preparation).
                return {'state':'dimension_observing','preparation_untitled':True,
                        'repeat_thirty':bool(cost and thirty),'cancel_xy':[870,515]}
            if cost and thirty:count={'repeat':30,'red_cost':5}
            elif leading and not cost:
                # 2026-11-13 account3: the game cleared the '30회 연속 전투' box;
                # the button read '5x10' and OCR never parsed it (3 min stop).
                # A leading 5 without the 5x30 artwork is the x10 button.
                count={'repeat':10,'red_cost':5}
            else:count=self.text.facts(image,im,(842,393,932,432),'dimension_cost')
            if not count:return {'state':'dimension_observing'}
            return {'state':'dimension_preparation',**title,**count,
                    'start_xy':[869,424],'repeat_xy':[791,357],'cancel_xy':[870,515]}
        return {}
