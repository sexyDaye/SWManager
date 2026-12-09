"""Shared local/Kakao admissions for all connected World Arena accounts."""
import logging
import time

from .world_arena_config import validation_accounts

LOG=logging.getLogger('swmanager')


def start_worker(manager,worker,practice=False):
    if worker.id not in validation_accounts(manager.cfg):
        raise ValueError('월드아레나 실행 허용 계정이 아닙니다.')
    if getattr(manager,'emergency',None) is not None and manager.emergency.is_set():
        raise ValueError('관리자 긴급정지 중입니다. 관리 재개 후 요청해 주세요.')
    cycle=getattr(worker,'world_cycle',None)
    if cycle is None:raise ValueError('월드아레나 프로필을 먼저 연결해야 합니다.')
    with worker.control:
        if getattr(worker,'stop',None) is not None and worker.stop.is_set():
            raise ValueError('관리자가 종료 중입니다.')
        store=getattr(worker,'store',None)
        if getattr(worker,'operation',None) or (store and store.unresolved(worker.id)):
            raise ValueError('진행 중이거나 결과가 불확실한 구매·판매를 먼저 확인해 주세요.')
        pending=cycle.task.get('start_requested') or {}
        batch=cycle.task.get('batch_request') or {}
        existing=bool(pending.get('batch')==30 and pending.get('until_empty') and bool(pending.get('practice'))==practice) or bool(
            cycle.active and not cycle.task.get('no_more_matches') and not cycle.task.get('input_fault')
            and batch.get('until_empty') and bool(batch.get('practice'))==practice)
        # The cycle owns permission/profile validation, wing limits, duplicate
        # intents, in-flight matches and fresh-screen admission. Never reset it.
        # 2026-12-04 practice: 일반전 (no wings, not in the ranked journal) — queue_command <account> world_arena_practice
        message=(cycle.request_batch_start(30,until_empty=True,practice=True) if practice
                 else cycle.request_batch_start(30,until_empty=True))
        intent=cycle.task.get('start_requested')
    paused=getattr(worker,'paused',None)
    if not existing or (paused is not None and paused.is_set()):
        try:manager.resume_worker(worker)
        except Exception:
            # A failed Resume must not leave a new hidden start queued.
            with worker.control:
                if not existing and intent and cycle.task.get('start_requested') is intent:
                    cycle.task.pop('start_requested',None)
                    cycle.task['start_error']='관리 재개 실패로 일괄 시작 요청을 취소했습니다.'
                    cycle.save()
            raise
    if not existing and hasattr(worker,'history'):worker.history.append((time.time(),message))
    return 'existing' if existing else 'accepted',message


def start_all(manager):
    results=[]
    for worker in list(manager.workers):
        account=getattr(worker,'account',{}) or {}
        name=str(account.get('summoner_name') or '').strip() or getattr(worker,'name',None) or worker.id
        try:state,detail=start_worker(manager,worker)
        except ValueError as exc:state,detail='blocked',str(exc)
        except Exception:
            LOG.exception('%s World Arena batch admission failed',worker.id)
            state,detail='blocked','월드아레나 요청을 접수하지 못했습니다.'
        results.append({'account':worker.id,'name':name,'state':state,'detail':detail})
    return results


def summary(results):
    if not results:return '연결된 계정이 없습니다.'
    counts={state:sum(r['state']==state for r in results) for state in ('accepted','existing','blocked')}
    lines=[f"새 접수 {counts['accepted']} · 기존 요청 {counts['existing']} · 접수 불가 {counts['blocked']}"]
    labels={'accepted':'접수','existing':'기존 요청 유지','blocked':'접수 불가'}
    for row in results:
        line=row['name']+' · '+labels[row['state']]
        if row['state']=='blocked':line+='\n'+row['detail']
        lines.append(line)
    return '\n\n'.join(lines)
