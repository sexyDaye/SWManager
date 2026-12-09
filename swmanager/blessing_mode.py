"""Finite Ameria refill exception, followed by ordinary energy-based management."""
import time
from .dungeons import SUPPORTED_DUNGEONS

def task(w):return w.store.flag(w.id,'blessing_mode') or {}
def managed(w):return bool(task(w).get('enabled'))
def idle(w):return managed(w) and task(w).get('phase')=='completed'
def consuming(w):return managed(w) and task(w).get('phase')!='completed'
def save(w,t):w.store.flag(w.id,'blessing_mode',t)

def entering(w):
    """Allow reaching the selected counter; this never authorizes a purchase."""
    t=task(w);ticket=w.remote_ticket or {}
    return bool(t.get('enabled') and t.get('phase')=='running'
        and t.get('target') in {'death','dragon','giant'}
        and (not ticket or ticket.get('action')=='dungeon:'+t['target']
             and not ticket.get('home_only') and not ticket.get('energy_hold_return')))

def menu(number,w):
    from .channel_menu import branch
    t=task(w);names={'dragon':'용던','death':'죽던','giant':'거던'}
    state={'running':'축복 소진 중','settling':'보상 정리·메인 복귀','completed':'축복 완료 · 일반 관리'}.get(t.get('phase'),'선택 전')
    return branch(w.name+' · 아메리아 축복 모드',
        f"{state}\n선택: {names.get(t.get('target'),'없음')}\n축복 소진 중 잔액 유지 기준 없이 300번개/90크리 충전\n소진 후 일반 관리 · 번개 50 이상 던전 재개 · 아레나·탐색 계속",
        [(name,f'{number}번 아메리아 {name} 시작') for name in ('죽던','용던','거던')]+
        [('소진 종료·메인 복귀',f'{number}번 아메리아 종료'),('일반 관리로 전환',f'{number}번 아메리아 모드 해제')])

def start(w,target,cid,callback):
    if w.cfg.get('mode')!='live' or w.emergency.is_set() or w.account.get('observation_only'):
        raise ValueError('LIVE 관리 가능한 계정에서만 설정할 수 있습니다.')
    if target=='off':
        if managed(w) and w.activity.active and w.activity.task.get('goal')=='ameria_complete':
            w.activity.task['enabled']=False;w.activity.save()
        save(w,{});w._ameria_positive_at=None
        callback(cid,'succeeded',w.name+': 축복 모드 해제 · 일반 관리');return
    if w.operation or w.store.unresolved(w.id):raise ValueError('진행 중인 구매·판매 확인 후 다시 요청해 주세요.')
    if target=='stop':
        t=task(w) or {'enabled':True,'target':w.store.flag(w.id,'dungeon') or 'dragon'}
        t.update(enabled=True,phase='settling');save(w,t)
        w.activity.request(cid,'ameria_complete',callback);return
    if target not in {'dragon','giant','death'}:raise ValueError('죽던·용던·거던을 선택하세요.')
    from .crystal_policy import allowed as crystal_allowed
    if not crystal_allowed(w.cfg):
        # The blessing is consumed by crystal refills; with crystals off it cannot run.
        raise ValueError('크리스탈 사용 안 함 설정이라 아메리아 축복(충전) 모드는 시작하지 않습니다.')
    previous=task(w)
    save(w,{'enabled':True,'phase':'running','target':target,'started':time.time()})
    w._ameria_positive_at=None
    try:w.start_remote(cid,'dungeon:'+target,callback)
    except Exception:
        save(w,previous);raise

def observe(w,o):
    t=task(w)
    if not t.get('enabled'):return False
    if t.get('phase')!='running':
        w._ameria_positive_at=None
        return True
    f=o.facts
    if f.get('dungeon') in SUPPORTED_DUNGEONS and f.get('dungeon')!=t.get('target'):
        w._ameria_positive_at=None
    if f.get('dungeon')==t.get('target') and f.get('difficulty')=='hard':
        n=f.get('ameria_remaining')
        if type(n) is int and 0<=n<=500:
            t.update(remaining=n,observed_at=time.time());save(w,t)
            w._ameria_positive_at=time.monotonic() if n>0 else None
            if n>0:
                # Keep the crystal block: normal policy resumes at zero.
                if w.arena_cycle.energy_hold:w.arena_cycle.leave_energy_hold(f.get('energy','축복 잔량 확인'))
                if w.arena_cycle.energy_return:
                    w.arena_cycle.energy_return=False;w.store.flag(w.id,'energy_notice_return',False)
            if n==0 and not w.operation and not w.store.unresolved(w.id):
                # Do not restart, refill, or let an old dungeon ticket override
                # the observed exhausted blessing. Existing sale flow settles.
                if w.remote_ticket:w.finish_remote('cancelled','축복 소진 · 보상 정리 후 완료')
                t['phase']='settling';save(w,t)
                w.activity.request('blessing-complete-'+w.id,'ameria_complete',lambda *a:None)
    return True

def complete(w):
    t=task(w);t.update(phase='completed',finished=time.time());save(w,t)
    w.store.flag(w.id,'arena_return_dragon',False)
    w.store.flag(w.id,'dungeon_change_pending',False)
    w.set_channel_repeat_batch()
    w._ameria_positive_at=None
    if w.remote_ticket:w.finish_remote('cancelled','축복 모드 완료')
    w.history.append((time.time(),'아메리아 모드 완료 · 일반 던전·아레나·탐색 관리'))

