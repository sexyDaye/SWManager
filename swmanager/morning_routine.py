"""Game-start order (user 2026-12-04, replaces the 2026-11-17 morning order).

  mailbox -> exploration (rewards, rune sale, one IV 500/150 only when the 8-hour cost is not
  covered, 8-hour start) -> Death B30 -> (that 30-run batch ends) -> World Boss 3 -> Arena wings.

User 2026-12-04 13:3x: "게임키잖아? 그럼 우편함 정리하고 탐색전투 선택판매하고 탐색전투 번충 500개짜리
해서 돌려놓고 그뒤로 에너지로 던전30회 돌리고 월드보스 3회돌리고 아레나날개소진하도록해야지 ...
월드아레나 진행중일땐 안해도 되지만 다른건 해야지".

Armed by every game login of the startup helper (any hour). Every input goes through the existing
owners (mailbox cycle, exploration request + crystal_policy one-time grant, dungeon change, World Boss
activity, Arena request). A World Arena batch/match always goes first; the order waits and continues.
A failed step is retried (MAX_TRIES) and then skipped -- the order never stops half way ('review').
The stored flag keeps its old name 'morning_routine' (reports, World Boss, exploration read it).
"""
import logging,time
LOG=logging.getLogger(__name__)
FLAG='morning_routine'
ACTIVE=frozenset({'mailbox','exploration','dungeon','dungeon_wait','world_boss','arena'})
MAX_AGE=6*3600              # an order not finished in 6 hours is retired
MAILBOX_SECONDS=360         # the mailbox cycle has its own 300 s limit
EXPLORATION_SECONDS=25*60   # the exploration request itself lives 6 h; the order moves on
BATCH_WAIT_SECONDS=90*60    # Death B30 batch end before World Boss (its entry stops a running batch)
BOSS_SECONDS=40*60
RETRY_SECONDS=300
MAX_TRIES=3
DUNGEON='death'

def routine_dungeon(w):
    """Design 40 (2026-12-09): 훈익's game-start dungeon is the Giant's (account/identity 'morning_routine_dungeon')."""
    return (getattr(w,'account',None) or {}).get('morning_routine_dungeon') or DUNGEON

def task(w):return w.store.flag(w.id,FLAG) or {}
def save(w,t):w.store.flag(w.id,FLAG,t)

def arm(w,day,run_id):
    """Every login of the startup helper (one run_id) starts the order once."""
    old=task(w)
    if old.get('run_id')==run_id:return
    now=time.time()
    t={'day':day,'run_id':run_id,'phase':'mailbox','started':now,'phase_at':now,
       'detail':'게임 접속 · 우편함 정리 확인 중'}
    save(w,t);LOG.info('%s game start routine armed: mailbox -> exploration(IV once) -> death30 -> world boss -> arena',w.id)

def active(w):return task(w).get('phase') in ACTIVE

def exploration_first(w):
    return bool(task(w).get('phase')=='exploration' and not getattr(w.arena_cycle,'request',None))

def advance(w,t,phase,detail):
    t.update(phase=phase,detail=detail,updated=time.time(),phase_at=time.time());save(w,t)
    LOG.info('%s game start routine phase=%s detail=%s',w.id,phase,detail)

def world_arena_busy(w):
    world=getattr(w,'world_cycle',None)
    if world is None:return False
    return bool(getattr(world,'active',False) or (getattr(world,'task',None) or {}).get('start_requested'))

def cancel_initial(w,ticket,why):
    """The automatic first-dungeon entry has not started yet: the order goes first."""
    if ticket and ticket.get('initial') and ticket.get('phase')=='requested':
        w.finish_remote('cancelled',why);return True
    return False

def tick(w,o,now,*,repeat_progress=None):
    t=task(w);phase=t.get('phase')
    if phase not in ACTIVE:return False
    wall=time.time()
    if wall-float(t.get('started') or wall)>MAX_AGE:
        advance(w,t,'expired','게임 접속 순서 6시간 초과 · 일반 관리 계속');return False
    if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set() or w.store.flag(w.id,'manual_pause'):return False
    if w.operation or w.store.unresolved(w.id):return False # Existing transaction owner must finish.
    if world_arena_busy(w) or w.tower_cycle.active:return False   # user: World Arena first, then the rest
    blessing=w.store.flag(w.id,'blessing_mode') or {}
    if blessing.get('enabled') and blessing.get('phase') in {'running','settling'}:return False
    cid='morning-'+t['day']+'-'+w.id
    ticket=w.remote_ticket or {};owned=ticket.get('id') in {cid+'-death','home-'+w.id}
    # A newer explicit user request always wins. Never replace it with a boot job.
    if ticket and not owned and not ticket.get('initial'):return False
    if w.activity.active and not str(w.activity.task.get('id','')).startswith(cid):return False
    # 2026-12-09 08:31-08:4x 옥절 (user "옥절은 왜저렇게 자꾸 멈춰요 ? 조치좀해요 제대로"): the automatic World Boss run
    # began at 00:04 and was cut by the night adb loss; after the login its task was still active. This order held
    # the village for the mailbox and then exploration, both of which yield to an active World Boss, while the
    # World Boss (ticked after this order) never got the screen -> nothing ran. A World Boss run already in
    # progress is short and finishes first; the order continues afterwards. All accounts.
    boss=getattr(w,'world_boss',None)
    if phase!='world_boss' and boss is not None and boss.active:return False
    # 2026-12-13 15:06 칸다소바: a Dimension Arena request is an explicit user request; the order waits until
    # its wings are spent (its dungeon ticket was cancelled by the request) and then continues. All accounts.
    darena=getattr(w,'dimension_arena',None)
    if darena is not None and darena.active:return False
    # 2026-12-13 18:19 희옥 (user "희옥이 조치하고 쟤 언제부터 저랬던거야"): the login after the 17:33 identity switch
    # armed the order while the automatic Inferas (red energy 126) batch was running. The game has one repeat
    # battle, so the order's death30 'open_repeat' opened the Inferas window -> 'No recovery rule for
    # dimension_running' and the account stood paused 1.5 h (the mailbox step had also timed out: the mailbox cycle
    # never starts during that batch). Mailbox, death30 and World Boss (its entry stops a running repeat) wait until
    # the batch ends; exploration (not a repeat battle) still runs. Their own timers start when the wait ends.
    dim=getattr(w,'dimension_cycle',None)
    if phase in {'mailbox','dungeon','world_boss'} and dim is not None and getattr(dim,'active',False):
        if wall-float(t.get('phase_at') or 0)>30 or not t.get('dimension_wait'):
            t.update(phase_at=wall,dimension_wait=True,detail='붉은번개 원정 끝까지 대기 · 끝나면 이어서');save(w,t)
        return False
    if t.pop('dimension_wait',None):save(w,t)
    # Recover the older low-energy cancellation that dropped its ticket but
    # left the morning death-change marker blocking Arena indefinitely.
    if (phase in {'dungeon','dungeon_wait','world_boss','arena'} and o.state=='dungeon_home' and w.streak>=2
            and w.arena_cycle.energy_hold and type(o.facts.get('energy')) is int and o.facts['energy']<50
            and not ticket and not w.activity.active and getattr(w,'expected',None) is None
            and t.get('dungeon_requested_at') and t.get('dungeon_attempts',0)>0
            and w.store.flag(w.id,'dungeon_change_pending')=='death'):
        w.store.flag(w.id,'dungeon','death')
        w.store.flag(w.id,'dungeon_change_pending',False)
        t.update(dungeon_status='cancelled',dungeon_success=False,
                 dungeon_detail='번개 회복 대기 · 종료된 아침 던전 이동 표시 정리')
        save(w,t);LOG.info('%s morning held dungeon marker retired; Arena remains eligible',w.id)
    stable=w.streak>=2 or w.cfg.get('paired_frame_confirmation')

    if phase=='mailbox':
        mb=getattr(w,'mailbox_cycle',None)
        options=getattr(mb,'options',None) or {}
        if mb is None or not options.get('enabled') or w.cfg.get('mode')!='live':
            advance(w,t,'exploration','우편함 자동 꺼짐 · 탐색 확인');return False
        mt=getattr(mb,'task',None) or {}
        if mt.get('enabled'):return False          # the mailbox cycle owns the screen (it ticks first)
        from .mailbox import hour_slot
        if (mt.get('finished',0)>=t['started']-5
                or mt.get('last_slot')==hour_slot(options.get('timezone','Asia/Seoul'))):
            advance(w,t,'exploration','우편함 정리 확인('+str(mt.get('note') or '완료')+') · 탐색 확인');return True
        if wall-float(t.get('phase_at') or wall)>MAILBOX_SECONDS:
            advance(w,t,'exploration','우편함 시작 확인 못함(6분) · 탐색 확인');return False
        if o.state!='dungeon_home':return False
        cancel_initial(w,ticket,'게임 접속 순서: 우편함 먼저')
        if w.arena_cycle.phase and not w.arena_cycle.request:w.arena_cycle.set_phase('')
        return True                                 # hold the idle village for the mailbox cycle

    if phase=='exploration':
        ex=w.exploration_cycle
        if (w.account.get('exploration',{}).get('target')!='chaos5'
                or not w.cfg.get('exploration_enabled',True)):
            advance(w,t,'dungeon','탐색 대상(레이드 5단계) 없음 · 던전 30회 준비');return False
        if w.arena_cycle.request:return False
        rid=t.get('exploration_request')
        if not rid:
            if o.state not in {'dungeon_home','running'} or not stable:return False
            cancel_initial(w,ticket,'게임 접속 순서: 탐색 먼저')
            rid='gamestart-'+str(t.get('run_id',''))[:8]+'-'+w.id
            def finished(command,status,detail,rid=rid):
                current=task(w)
                if current.get('exploration_request')!=rid:return
                current.update(exploration_status=status,exploration_detail=detail,exploration_done=time.time())
                save(w,current)
            t.update(exploration_request=rid,exploration_request_at=wall);save(w,t)
            try:
                # User 2026-12-04: the game start buys IV 500/150 once when the 8-hour cost is not
                # covered (crystal_policy one-time grant, same limits as the owner '탐색 8시간 시작').
                result=ex.request(rid,finished,source='game_start')
            except ValueError as exc:
                t=task(w);t.update(exploration_status='failed',exploration_detail=str(exc),exploration_done=time.time());save(w,t)
            else:
                t=task(w)
                if result=='kept':    # an owner request is already running: wait for it, do not add one
                    t.pop('exploration_done',None);t['exploration_wait_existing']=True;save(w,t)
            t=task(w)
        if t.get('exploration_wait_existing'):
            if not ex.pending_request() and not ex.active:
                advance(w,t,'dungeon','먼저 접수된 탐색 요청 끝 · 던전 30회 준비');return False
        elif t.get('exploration_done'):
            advance(w,t,'dungeon','탐색: '+str(t.get('exploration_detail') or t.get('exploration_status'))+' · 던전 30회 준비')
            return False
        elif (not ex.pending_request() and not ex.active
                and wall-float(t.get('exploration_request_at') or wall)>30):
            # The request ended while its callback was lost (manager restart): nothing left to wait for.
            advance(w,t,'dungeon','탐색 요청 끝(결과는 탐색 기록) · 던전 30회 준비');return False
        if wall-float(t.get('phase_at') or wall)>EXPLORATION_SECONDS:
            advance(w,t,'dungeon','탐색 요청 25분 대기(요청은 6시간 유지) · 던전 30회 준비');return False
        if o.state in {'finished','sold'}:return False   # the sale/reward audit owns a result
        if o.state=='dungeon_home' and w.arena_cycle.phase and not w.arena_cycle.request:
            w.arena_cycle.set_phase('') # No live battle or explicit request here.
        # Drive the exploration owner from here so nothing else takes the village first
        # (its request_tick folds an open repeat window, opens exploration, buys/starts).
        consumed=ex.tick(o,now)
        return bool(consumed or ex.active or o.state=='dungeon_home' or o.state.startswith('exploration_'))

    if phase=='dungeon':
        dungeon=routine_dungeon(w)
        p=repeat_progress or {}
        running=(o.state=='running' and o.facts.get('dungeon')==dungeon and o.facts.get('difficulty')=='hard'
                 and o.facts.get('battle_supported') is not False and (p.get('total')==30 or str(o.facts.get('repeat'))=='30'))
        folded=(o.state=='dungeon_home' and o.facts.get('battle_button') and t.get('dungeon_success')
                and w.store.flag(w.id,'dungeon')==dungeon)
        key=(o.state,dungeon,bool(running),bool(folded)) if running or folded else None
        prior,count=getattr(w,'_morning_death_proof',(None,0))
        count=count+1 if key and key==prior else 1 if key else 0
        w._morning_death_proof=(key,count)
        if (w.streak>=2 or count>=2) and (running or folded):
            advance(w,t,'dungeon_wait','죽던 30회 실행 확인 · 30회 끝나면 월드보스');return True
        energy=o.facts.get('energy')
        if (o.state=='dungeon_home' and w.arena_cycle.energy_hold and type(energy) is int and energy<50
                and not ticket and not w.activity.active):
            advance(w,t,'world_boss','번개 50 미만 회복 대기 · 월드보스 준비');return True
        if ticket or w.activity.active:return False
        if getattr(w,'expected',None) not in (None,{'running'},{'finished_no_sale'}):return False
        if o.state not in {'dungeon_home','running','finished','sold','restart','dungeon_restart','dungeon_map','dungeon_world','dungeon_list'}:return False
        if w.streak<2 and not w.cfg.get('paired_frame_confirmation'):return True
        if t.get('dungeon_attempts',0)>=MAX_TRIES:
            advance(w,t,'world_boss','죽던 30회 시작 확인 못함(3번) · 월드보스 준비');return False
        def finished(command,status,detail):
            current=task(w)
            if current.get('run_id')!=t.get('run_id') or current.get('phase')!='dungeon':return
            current.update(dungeon_status=status,dungeon_detail=detail,dungeon_success=status=='succeeded');save(w,current)
        # Existing audited switch/reward/recharge/start path owns every input.
        t.update(dungeon_requested_at=time.time(),dungeon_attempts=t.get('dungeon_attempts',0)+1);save(w,t)
        try:w.start_remote(cid+'-death','dungeon:'+dungeon,finished)
        except ValueError as exc:
            t['detail']='죽던 준비 화면 전환 대기 · '+str(exc);save(w,t)
            return False
        return True

    if phase=='dungeon_wait':
        # World Boss entry stops a running repeat (design 20), so the 30-run batch ends first.
        f=o.facts
        ended=o.state in {'finished','sold'}
        hold=o.state=='dungeon_home' and bool(w.arena_cycle.energy_hold) and not f.get('battle_button')
        idle=(o.state=='dungeon_home' and not f.get('battle_button') and f.get('idle_facility_verified')
              and w.streak>=2 and not ticket and not w.activity.active)
        waited=wall-float(t.get('phase_at') or wall)>BATCH_WAIT_SECONDS
        if not (ended or hold or idle or waited):return False
        advance(w,t,'world_boss','던전 30회 '+('90분 진행 · ' if waited and not (ended or hold or idle) else '묶음 끝 · ')+'월드보스 준비')
        t=task(w);phase='world_boss'

    if phase=='world_boss':
        boss=w.world_boss
        if t.get('boss_done'):
            advance(w,t,'arena','월드보스: '+str(t.get('boss_detail') or t.get('boss_status'))+' · 아레나 날개 소진');return False
        if boss.active or (w.activity.active and w.activity.task.get('goal')=='world_boss'):return False
        if t.get('boss_requested_at') and wall-float(t['boss_requested_at'])>BOSS_SECONDS:
            advance(w,t,'arena','월드보스 결과 확인 시간 초과 · 아레나 날개 소진');return False
        if t.get('boss_requested_at') and wall-float(t['boss_requested_at'])<20:return False
        if boss.daily()['played']>=3:
            advance(w,t,'arena','월드보스 오늘 3/3 완료 · 아레나 날개 소진');return False
        info=boss.available_info()
        if info:
            from .world_boss import unavailable_text
            advance(w,t,'arena',unavailable_text(info)+' · 아레나 날개 소진');return False
        if (w.cfg.get('mode')!='live' or w.account.get('observation_only')
                or w.account.get('activity_mode')=='world_arena_only'):
            advance(w,t,'arena','월드보스 대상 아님 · 아레나 날개 소진');return False
        if t.get('boss_tries',0)>=MAX_TRIES:
            advance(w,t,'arena','월드보스 '+str(MAX_TRIES)+'번 시도 · 2시간 점검이 이어서 · 아레나 날개 소진');return False
        if ticket or w.activity.active:return False
        if getattr(w,'expected',None) not in (None,{'running'},{'finished_no_sale'},{'finished','sold'}):return False
        if o.state not in {'dungeon_home','finished','sold','running'} or not stable:return False
        if wall<t.get('boss_retry_at',0):return False
        rid=cid+'-boss-'+str(t.get('boss_tries',0)+1)
        def finished(command,status,detail,rid=rid):
            current=task(w)
            if current.get('boss_request')!=rid:return
            current.update(boss_status=status,boss_detail=detail,boss_done=time.time());save(w,current)
        t.update(boss_request=rid,boss_requested_at=wall,boss_tries=t.get('boss_tries',0)+1);save(w,t)
        w.store.flag(w.id,'world_boss_check_at',wall)    # the 2-hour World Boss check starts from here
        try:w.start_remote(rid,'world_boss',finished)
        except ValueError as exc:
            t=task(w);t.pop('boss_requested_at',None)
            if t.get('boss_tries',0)>=MAX_TRIES:
                advance(w,t,'arena','월드보스 시작 못함('+str(exc)+') · 2시간 점검이 다시 · 아레나 날개 소진');return False
            t.update(boss_retry_at=wall+60,detail='월드보스 시작 대기 · '+str(exc));save(w,t)
            return False
        return True

    if phase=='arena':
        if ticket or w.activity.active:return False
        if getattr(w,'expected',None) not in (None,{'running'},{'finished_no_sale'}):return False
        if w.arena_cycle.request or w.arena_cycle.phase:return False
        if o.state not in {'dungeon_home','running','finished','sold'} or not stable:return False
        if wall<float(t.get('arena_retry_at') or 0):return False
        run=t.get('run_id')
        def finished(command,status,detail):
            current=task(w)
            if current.get('run_id')!=run or current.get('phase')!='arena':return
            current['arena_status']=status
            if status=='succeeded' or current.get('arena_tries',0)>=MAX_TRIES:
                advance(w,current,'done',detail if status=='succeeded' else '아레나 '+str(current.get('arena_tries'))+'번 시도 · '+str(detail))
            else:
                current.update(arena_retry_at=time.time()+RETRY_SECONDS,detail='아레나 5분 뒤 다시 · '+str(detail));save(w,current)
                LOG.info('%s game start routine arena retry later: %s',w.id,detail)
        t['arena_tries']=t.get('arena_tries',0)+1;save(w,t)
        try:w.arena_cycle.start_request(cid+'-arena',finished)
        except ValueError as exc:
            t=task(w);t.update(arena_tries=max(0,t.get('arena_tries',1)-1),arena_retry_at=wall+2,
                               detail='아레나 준비 화면 전환 대기 · '+str(exc));save(w,t)
            return False
        t=task(w)
        if t.get('phase')=='arena':t['arena_requested_at']=time.time();save(w,t)
        return False # Normal ArenaCycle now owns background folding and battle.
    return False
