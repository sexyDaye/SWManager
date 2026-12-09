"""Explicit management controls; emergency release never resets transactions."""
from contextlib import ExitStack

def resume_worker(manager, worker):
    if worker not in manager.workers:
        raise ValueError('연결된 계정을 선택해 주세요.')
    challenge=getattr(worker,'challenge',None)
    if challenge and challenge.defer(None,'resume',None):return
    with manager.control_lock:
        # Same lock order as worker input: worker control, then mouse transaction.
        with ExitStack() as locks:
            for item in manager.workers:locks.enter_context(item.control)
            coordinators={id(c):c for item in manager.workers
                          if (c:=getattr(item.device,'coordinator',None)) is not None}
            for coordinator in coordinators.values():locks.enter_context(coordinator.lock)
            if any(item.stop.is_set() for item in manager.workers):
                raise ValueError('관리자가 종료 중입니다. 종료가 완료된 뒤 다시 실행해 주세요.')
            latched=manager.emergency.is_set() or any(c.emergency.is_set() for c in coordinators.values())
            marker=None
            if getattr(manager,'cfg',{}).get('input_backend')=='mumu_direct':
                from pathlib import Path
                marker=Path(manager.cfg['data_dir'])/'STOP'
                if marker.exists():manager.emergency.set();latched=True
            if latched:
                for item in manager.workers:
                    desktop=getattr(item.device,'desktop',None)
                    if desktop is not None and desktop.emergency_pressed():
                        raise ValueError('F8 긴급정지 키를 놓은 뒤 재개를 눌러 주세요.')
                # Clearing the shared latch must not wake an unselected account.
                for item in manager.workers:
                    item.pause('global_emergency_stop')
                    item.reason='global_emergency_stop'
                for coordinator in coordinators.values():coordinator.emergency.clear()
                if marker is not None:marker.unlink(missing_ok=True)
                manager.emergency.clear()
            # Existing purchase reconciliation and fresh-frame checks remain intact.
            worker.resume()
            activity=getattr(worker,'activity',None)
            if activity and activity.active and activity.task.get('goal')=='pause':
                # Explicit Resume revokes a queued "finish then pause" request;
                # otherwise the account keeps returning home after every resume.
                cid=activity.task.get('id');callback=activity.callback
                activity.task['enabled']=False;activity.save()
                tower=worker.tower_cycle
                tower.task.pop('stop_requested',None);tower.save()
                if cid and callback:callback(cid,'cancelled',worker.name+': 명시적 재개로 일시정지 예약 취소')
            # Resume after manual rune cleanup must revisit the old hold. The
            # normal owners retain energy/refill/team policies; a fresh full
            # result rearms the hold instead of repeatedly retrying it.
            from .rune_inventory import request_recheck
            request_recheck(worker)

def emergency_stop(manager):
    with manager.control_lock:
        manager.emergency_generation=getattr(manager,'emergency_generation',0)+1
        manager.emergency.set()
        for worker in manager.workers:worker.pause('global_emergency_stop')
