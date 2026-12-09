"""Shared World Boss admissions for manager and authenticated Kakao commands."""
import time
import uuid


def start_worker(worker,callback=None):
    with worker.control:
        existing=(worker.world_boss.active or worker.activity.active and worker.activity.task.get('goal')=='world_boss')
        if existing:return 'existing','진행 중인 요청 유지'
        if worker.world_boss.daily()['played']>=3:return 'existing','오늘 3/3회 완료 · 현재 관리 유지'
        info=worker.world_boss.available_info()
        if info:
            from .world_boss import unavailable_text
            return 'existing',unavailable_text(info)+' · 그때 자동 진행'
        worker.start_remote(uuid.uuid4().hex,'world_boss',callback or (
            lambda cid,status,detail:worker.history.append((time.time(),detail))))
        return 'accepted','오늘 남은 횟수 · 최대 3회 접수'


def start_all(manager):
    rows=[]
    for worker in list(manager.workers):
        name=str(worker.account.get('summoner_name') or worker.name)
        try:state,detail=start_worker(worker)
        except ValueError as exc:state,detail='blocked',str(exc)
        except Exception:state,detail='blocked','월드보스를 접수하지 못했습니다.'
        rows.append(dict(account=worker.id,name=name,state=state,detail=detail))
    return rows


def summary(rows):
    labels={'accepted':'접수','existing':'기존 요청 유지','blocked':'접수 불가'}
    return '\n'.join(r['name']+' · '+labels[r['state']]+' · '+r['detail'] for r in rows) or '연결된 계정이 없습니다.'


def menu(number,worker):
    from .channel_menu import branch
    daily=worker.world_boss.daily();auto=bool(worker.store.flag(worker.id,'world_boss_auto'))
    from .world_boss import unavailable_text
    info=worker.world_boss.available_info()
    return branch(str(worker.account.get('summoner_name') or worker.name)+' · 월드보스',
        f"오늘 {daily['played']}/3회 · 매일 자동 {'켜짐' if auto else '꺼짐'}\n"
        +(unavailable_text(info)+' · 그때 자동 진행\n' if info else '')+
        '매 판 몬스터 자동배치 · 크리스탈 사용 안 함(번개 부족 시 남은 횟수 유지)',
        [('오늘 남은 횟수 실행',f'{number}번 월드보스 시작'),('월드보스 중지',f'{number}번 월드보스 중지'),
         ('매일 자동 '+('끄기' if auto else '켜기'),f'{number}번 월드보스 자동 '+('끄기' if auto else '켜기')),
         ('뒤로',f'{number}번 전투 메뉴')])
