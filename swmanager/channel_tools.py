"""Owner-only convenience commands, dispatched after skill authentication."""
import re
import time
import uuid
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

UNHANDLED = object()

def tower_busy(worker):
    """시험의탑을 진행 중이거나 시탑으로 바꾸는 중인 계정 (전체 시탑 중지 대상, 2026-12-15)."""
    tower=getattr(worker,'tower_cycle',None);activity=getattr(worker,'activity',None)
    return bool(tower is not None and tower.active or activity is not None and getattr(activity,'active',False)
                and str(activity.task.get('goal','')).startswith('tower:'))


def menu():
    from .channel_menu import home
    return home()


def handle(commands, owner, text):
    text=text.strip(); manager=commands.manager
    # 2026-12-09 v1.2.0: SWC 챌린지·SWC 스페셜배틀 제거(archive/swc-challenge-20261209.zip). 옛 명령에는 안내만.
    if re.search(r'챌린지|(?i:swc)',text):
        from .channel_menu import branch
        from .challenge import REMOVED
        return branch('SWC 챌린지',REMOVED,[('메뉴','메뉴')])
    # 2026-11-29 22:50 (user: 카톡이랑 관리자에서 리플레이 수집하는 기능): World Arena replay study (design 09).
    replay=re.fullmatch(r'(?:([123])\s*번(?:\s*계정)?|(전체|모두|모든\s*계정))\s*(?:월드\s*아레나\s*)?리플(?:레이)?(?:\s*(?:수집|녹화|공부))?(?:\s*(시작|중지|현황))?',text)
    if replay:
        from .channel_menu import branch
        from . import replay_study
        targets=[w for w in manager.workers if not replay[1] or w.id=='account'+replay[1]]
        verb=replay[3] or '시작';rows=[]
        for worker in targets:
            name=str(worker.account.get('summoner_name') or worker.name)
            if verb=='현황':rows.append(replay_study.status_line(worker.id,name))
            elif verb=='중지':rows.append(name+' · '+replay_study.stop(worker.id))
            else:rows.append(name+' · '+replay_study.start(worker.id))
        rows.append('');rows.append(replay_study.learn_line())
        prefix=(replay[1]+'번') if replay[1] else '전체'
        return branch(prefix+' 리플레이 수집 · '+verb,'\n'.join(rows)+
            ('\n\n100경기마다 자동 분석 · 관전만 하고 전투·구매 없음' if verb=='시작' else ''),
            [('수집 현황',prefix+' 리플레이 현황'),('수집 중지',prefix+' 리플레이 중지'),('메뉴','메뉴')])
    boss_auto=re.fullmatch(r'([123])\s*번\s*월드\s*보스\s*자동\s*(켜기|끄기)',text)
    if boss_auto:
        from .world_boss_controls import menu
        worker=commands.worker('account'+boss_auto[1])
        worker.store.flag(worker.id,'world_boss_auto',boss_auto[2]=='켜기')
        return menu(boss_auto[1],worker)
    boss_menu=re.fullmatch(r'([123])\s*번\s*월드\s*보스\s*(?:메뉴|현황)',text)
    if boss_menu:
        from .world_boss_controls import menu
        return menu(boss_menu[1],commands.worker('account'+boss_menu[1]))
    if re.fullmatch(r'(?:전체|모두|모든\s*계정)\s*월드\s*보스(?:\s*3(?:회|판))?(?:\s*(?:시작|실행))?',text):
        from .channel_menu import branch
        from .remote import command_label
        rows=[]
        for worker in manager.workers:
            name=str(worker.account.get('summoner_name') or worker.name)
            try:
                info=worker.world_boss.available_info() if not worker.world_boss.active else None
                if info:
                    # 2026-11-19 19:00: the batch said '접수' while every account was
                    # before spawn time; show the game's time instead of queueing.
                    from .world_boss import unavailable_text
                    rows.append(name+' · '+unavailable_text(info)+' · 그때 자동 진행');continue
                _,created=commands.queue_command(owner,worker.id,'world_boss')
                complete=worker.world_boss.daily()['played']>=3 and not worker.world_boss.active
                rows.append(name+' · '+('접수' if created else '오늘 3/3회 완료' if complete else '기존 요청 유지'))
            except ValueError as exc:rows.append(name+' · 접수 불가 · '+str(exc))
        return branch('전체 월드보스 · 요청 결과','\n'.join(rows)+
            '\n\n오늘 남은 횟수만 최대 3회 실행합니다. 접수는 완료가 아닙니다.',
            [('전체 현황','현황'),('결과 조회','결과 조회'),('메뉴','메뉴')])
    # 2026-11-28 18:45 user: "카톡으로 세계정 한번에 돌리는 멘트가 없는데?" -> also '세계정/3계정', '8시간' before or after.
    if re.fullmatch(r'(?:전체|모두|모든\s*계정|세\s*계정|3\s*계정)(?:\s*계정)?\s*(?:8\s*시간\s*)?탐색(?:\s*전투)?(?:\s*8\s*시간)?(?:\s*(?:시작|진행|재시작|돌리기|돌려\s*줘|해\s*줘))?',text):
        # 2026-11-28 user: "전체 8시간 탐색전투 시작 … 크리스탈 제한없이 1회에 한해" (design 06).
        from .channel_menu import branch
        rows=[]
        for worker in manager.workers:
            name=str(worker.account.get('summoner_name') or worker.name)
            try:
                _,created=commands.queue_command(owner,worker.id,'exploration:start')
                rows.append(name+' · '+('접수' if created else '기존 요청 유지'))
            except ValueError as exc:rows.append(name+' · 접수 불가 · '+str(exc))
        return branch('전체 탐색 8시간 · 요청 결과','\n'.join(rows)+
            '\n\n· 진행 중이면 남은 시간만 확인'
            '\n· 번개 부족 시 계정마다 크리스탈 150(번개 500) 1회 · 이 요청만'
            '\n· 아레나·월드보스·차원아레나는 끝난 뒤, 월드아레나는 현재 경기 뒤 시작'
            '\n\n접수는 완료가 아닙니다.',
            [('결과 조회','결과 조회'),('전체 현황','현황'),('메뉴','메뉴')])
    if text in {'자동 시작 현황','자동 시작 준비','자동 시작 켜기','자동 시작 끄기'}:
        from .channel_menu import branch
        service=getattr(manager,'daily_startup',None)
        if service is None:return '자동 시작 기능을 불러오지 못했습니다'
        message=''
        if text=='자동 시작 준비':message=service.request()
        elif text in {'자동 시작 켜기','자동 시작 끄기'}:
            service.set_enabled(text=='자동 시작 켜기');message='예약 변경 완료 · 긴급정지와 기존 작업 유지'
        return branch('아침 자동 시작','\n'.join(x for x in (message,service.summary()) if x),
                      [('새로고침','자동 시작 현황'),('지금 시작 준비','자동 시작 준비'),('켜기','자동 시작 켜기'),('끄기','자동 시작 끄기'),('뒤로','설정 메뉴')])
    blessing=re.fullmatch(r'([123])\s*번\s*아메리아(?:\s*축복)?\s*모드',text)
    if blessing:
        from .blessing_mode import menu
        return menu(blessing[1],commands.worker('account'+blessing[1]))
    if re.fullmatch(r'(?:전체|모두|모든\s*계정)\s*(?:월드\s*아레나|월레나|실레나)(?:\s*(?:30판\s*)?(?:시작|실행|이어하기))?',text):
        from .world_arena_controls import start_all,summary
        from .channel_menu import branch
        body=summary(start_all(manager))
        return branch('전체 월드아레나 · 요청 결과',body+
            '\n\n각 계정의 남은 월드아레나 날개를 소모합니다. 진행 중인 경기와 요청은 유지합니다.'
            '\n\n접수는 완료가 아닙니다. 실제 진행은 전체 현황에서 확인하세요.',
            [('전체 현황','현황'),('메뉴','메뉴')])
    ameria = re.fullmatch(r'(?:([123])\s*번(?:\s*계정)?\s*)?아[메멜]리아(?:의)?(?:\s*(?:축복|행운))?\s*(?:조회|잔량)', text)
    if ameria:
        from .channel_menu import branch
        from .reports import ameria_balance_text
        number = ameria[1]
        if number:
            worker = commands.worker('account'+number)
            return branch(worker.name+' · 아메리아 조회', ameria_balance_text(worker.status()),
                          [('다시 조회', f'{number}번 아메리아 조회'), ('뒤로', f'{number}번 현황')])
        lines = [f'{worker.name} · {ameria_balance_text(worker.status())}' for worker in manager.workers]
        return branch('아메리아 조회', '\n'.join(lines), [('다시 조회', '아메리아 조회'), ('메뉴', '메뉴')])
    # 2026-12-10 design 42: '3번 훈익 전환' / '3번 희옥으로 전환' / '3번 희옥 월드아레나' (switch, then World Arena 30).
    ident=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(\S+?)(?:으로|로)?\s*(전환|교대|월드\s*아레나|월레나)(?:\s*(?:시작|해\s*줘|돌려\s*줘))?',text)
    if ident:
        from .identity_rotation import key_by_name,request_user
        from .channel_menu import branch
        try:w=commands.worker('account'+ident[1])
        except Exception:w=None
        key=key_by_name(getattr(w,'account',None) or {},ident[2]) if w is not None else None
        if key is not None:
            try:message=request_user(manager,w,key,world_arena=ident[3] not in ('전환','교대'))
            except ValueError as exc:message=str(exc)
            return branch('계정 전환',message,[(ident[1]+'번 현황',ident[1]+'번 현황'),('메뉴','메뉴')])
    world=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(?:월드\s*아레나|월레나|실레나)(?:\s*(현황|메뉴|검증|시작|30판 시작|중지))?',text)
    if world:
        from .channel_menu import branch
        from .world_arena_config import validation_accounts
        allowed=validation_accounts(getattr(manager,'cfg',{}))
        account='account'+world[1]
        if account not in allowed and world[2] in ('검증','시작','30판 시작'):
            targets='·'.join(a.removeprefix('account')+'번' for a in allowed) or '없음'
            return branch('월드아레나 검증 허용 전','현재 실전 검증 허용 계정: '+targets+'\n같은 공통 엔진을 사용하지만 이 계정의 검증 허용 설정은 꺼져 있습니다.',[('메뉴','메뉴')])
        w=commands.worker(account);cycle=getattr(w,'world_cycle',None)
        message='화면 어댑터 검증 대기 · 자동 매칭 차단'
        if cycle:
            if world[2] in ('검증','시작','30판 시작'):
                if manager.cfg.get('input_backend')=='mumu_direct' and world[2]!='검증':
                    try:
                        with w.control:message=cycle.request_batch_start(30,until_empty=True)
                        manager.resume_worker(w)
                    except ValueError as exc:message=str(exc)
                else:
                    with w.control:
                        try:message=(cycle.request_daily_run() if world[2]=='30판 시작' or
                                     (world[2]=='시작' and cycle.task.get('live_verified')) else cycle.request_validation())
                        except ValueError as exc:message=str(exc)
            elif world[2]=='중지':
                with w.control:message=cycle.stop_validation()
            elif cycle.task.get('phase')=='daily_complete':message='오늘 월드아레나 30판 완료 · 추가 매칭 없음'
            elif cycle.task.get('input_fault'):
                message='입력 점검으로 새 매칭 중지 · '+('현재 경기 처리 중' if cycle.runtime and cycle.runtime.controller.budget.data.get('pending') else '재개 대기')
            elif cycle.active:message=w.name+(' 남은 날개 소모 중' if cycle.task.get('run_daily') else ' 1경기 검증 진행 중')
            elif cycle.task.get('live_verified'):message='월드아레나 대기 중'
            from .world_arena_live import day
            score=cycle.journal.summary(day(),account) if hasattr(cycle,'journal') else cycle.task.get('summary',{})
            message=f"오늘 {score.get('played',0)}판 · {score.get('wins',0)}승 {score.get('losses',0)}패 {score.get('draws',0)}무\n"+message
            if cycle.task.get('phase')=='halted':message+='\n입력 지연으로 추가 매칭을 중단했습니다.'
        items=[('새로고침',world[1]+'번 월드아레나 현황')]
        if account in allowed:
            items.append(('날개 소진 시작/이어하기',world[1]+'번 월드아레나 30판 시작') if manager.cfg.get('input_backend')=='mumu_direct' else ('남은 날개 사용',world[1]+'번 월드아레나 30판 시작') if cycle and cycle.task.get('live_verified') else ('1경기 검증',world[1]+'번 월드아레나 검증'))
        else:message+='\n공통 엔진 · 이 계정의 실전 검증 허용 설정은 꺼져 있습니다.'
        items.extend([('새 매칭 중지',world[1]+'번 월드아레나 중지'),('뒤로',world[1]+'번 현황')])
        return branch(world[1]+'번 · 월드아레나',message,items)
    refresh=re.fullmatch(r'([123])\s*번\s*차원(?:홀|던전)?\s*(?:드롭\s*갱신|정보\s*새로고침)',text)
    if refresh:
        commands.worker('account'+refresh[1])
        from .dimension_drops import menu as drop_choices
        return drop_choices(refresh[1])
    collect=re.fullmatch(r'([123])\s*번\s*차원(?:홀|던전)?\s*재수집\s*메뉴',text)
    if collect:
        commands.worker('account'+collect[1])
        from .channel_menu import branch
        return branch('게임 화면에서 드롭 정보 다시 수집',
            '현재 전투와 보상을 정리한 뒤 6개 지역의 정보 화면을 직접 이동합니다. 몇 분간 사냥이 중단될 수 있습니다. 새 전투는 시작하지 않으며, 끝나면 일반 관리로 돌아갑니다.',
            [('게임에서 수집 시작',f'{collect[1]}번 차원 화면 수집 시작'),('취소 · 룬 조회',f'{collect[1]}번 차원 정보 메뉴')])
    battle=re.fullmatch(r'([123])\s*번\s*차원(?:홀|던전)?\s*전투\s*메뉴(?:\s+(2))?',text)
    if battle:
        commands.worker('account'+battle[1])
        from .dimension import battle_menu
        return battle_menu(battle[1],1 if battle[2] else 0)
    drop_menu=re.fullmatch(r'([123])\s*번\s*차원(?:홀|던전)?\s*정보\s*메뉴(?:\s+(2))?',text)
    if drop_menu:
        commands.worker('account'+drop_menu[1])
        from .dimension_drops import menu as drop_choices
        return drop_choices(drop_menu[1],1 if drop_menu[2] else 0)
    drop_lookup=re.fullmatch(r'([123])\s*번\s*차원(?:홀|던전)?\s*(카르잔|엘루니아|루메르|칼데룬|세이크리온|인페라스)\s*드롭',text)
    if drop_lookup:
        w=commands.worker('account'+drop_lookup[1])
        from .dimension_drops import Catalog
        from .dimension import normalize
        from .channel_menu import branch
        return branch('차원던전 획득 룬',Catalog(w.cfg['data_dir']).description(normalize(drop_lookup[2])),
            [('다른 지역 룬 보기',f'{drop_lookup[1]}번 차원 정보 메뉴'),('이 지역 30회 시작',f'{drop_lookup[1]}번 차원 {drop_lookup[2]} 시작'),('뒤로',f'{drop_lookup[1]}번 차원 메뉴')])
    dimension_menu=re.fullmatch(r'([123])\s*번\s*차원(?:홀|던전)?\s*메뉴',text)
    if dimension_menu:
        commands.worker('account'+dimension_menu[1])
        from .dimension import menu as dimension_choices
        return dimension_choices(dimension_menu[1])
    from .channel_menu import home, branch, account_branch
    numbers=[w.id.removeprefix('account') for w in manager.workers] if manager is not None else ['1','2','3']
    if text in {'홈','시작','메뉴','도움말','명령어','안녕','안녕하세요','편의 메뉴','편의메뉴','기능','기능 목록','계정관리','계정 관리'}:return home(manager.workers)
    # 2026-12-15 user: "일괄 시탑노말 시탑하드도 기능만들어줘요" (design 08): every account gets the same
    # tower:normal / tower:hard / tower:stop request as its own 시험의탑 button, through queue_command.
    tower_batch=re.fullmatch(r'(?:전체|모두|모든\s*계정|일괄)\s*(?:시험의\s*탑|시탑)\s*(노말|하드|중지)(?:\s*(?:시작|진행|실행))?',text)
    if tower_batch:
        from .reports import account_summary
        action='tower:'+{'노말':'normal','하드':'hard','중지':'stop'}[tower_batch[1]]
        title='전체 시험의탑 '+tower_batch[1]
        results=[];accepted=existing=blocked=0
        for worker in manager.workers:
            name=account_summary(worker.status())['name']
            # tower:stop is a settle-and-pause request in the engine: never send it to an account
            # that is not on the tower (it would stop that account's dungeon management).
            if action=='tower:stop' and not tower_busy(worker):
                results.append(name+' · 시험의탑 진행 중 아님 · 그대로 둠');continue
            try:
                _,created=commands.queue_command(owner,worker.id,action)
                if created:accepted+=1;state='접수'
                else:existing+=1;state='기존 요청 유지'
                results.append(name+' · '+state)
            except ValueError as exc:
                blocked+=1;results.append(name+' · 접수 불가\n'+str(exc))
        tail=('시험의탑 관리를 중지합니다(진행 중인 전투는 끝까지).' if action=='tower:stop' else
              '현재 전투·보상 정리 후 기존 5마리로 10층씩 '+tower_batch[1]+' 100층까지 진행합니다.')
        description=(f'새 접수 {accepted} · 기존 요청 {existing} · 접수 불가 {blocked}\n\n'+'\n\n'.join(results)+
            '\n\n'+tail+'\n접수는 완료가 아닙니다. 결과 조회 또는 전체 현황에서 확인하세요.') if results else '연결된 계정이 없습니다.'
        return branch(title+' · 요청 결과',description,
            [('결과 조회','결과 조회'),('전체 현황','현황'),('메뉴','메뉴')])
    arena_batch=re.fullmatch(r'(?:전체|모두|모든\s*계정)\s*(차원\s*아레나|일반\s*아레나|아레나|날개\s*소모)(?:\s*날개\s*소모)?(?:\s*(?:시작|실행))?',text)
    if arena_batch:
        from .reports import account_summary
        action='dimension_arena' if arena_batch[1].startswith('차원') else 'arena'
        title='전체 '+('차원아레나' if action=='dimension_arena' else '일반아레나')
        results=[];accepted=existing=blocked=0
        for worker in manager.workers:
            name=account_summary(worker.status())['name']
            try:
                _,created=commands.queue_command(owner,worker.id,action)
                if created:accepted+=1;state='접수'
                else:existing+=1;state='기존 요청 유지'
                results.append(name+' · '+state)
            except ValueError as exc:
                blocked+=1;results.append(name+' · 접수 불가\n'+str(exc))
        description=(f'새 접수 {accepted} · 기존 요청 {existing} · 접수 불가 {blocked}\n\n'+'\n\n'.join(results)+
            '\n\n현재 전투와 보상 정리 후 날개를 소모하고 하던 던전으로 복귀합니다.\n접수는 완료가 아닙니다. 결과 조회 또는 전체 현황에서 확인하세요.') if results else '연결된 계정이 없습니다.'
        return branch(title+' · 요청 결과',description,
            [('결과 조회','결과 조회'),('전체 현황','현황'),('메뉴','메뉴')])
    if text in {'전체현황','전체 현황','일괄현황','일괄 현황'}:
        from .reports import format_report
        return manager.channel_report() if hasattr(manager,'channel_report') else format_report([w.status() for w in manager.workers])
    honor=re.fullmatch(r'(?:명예\s*훈장|통계)(?:\s*(현황|일별|월별|연별))?',text)
    if honor:
        # User 2026-11-13: '통계' (was '명예훈장'): medals per account plus
        # today's Arena / Dimension Arena win rates and energy spent.
        kind={'일별':'daily','월별':'monthly','연별':'yearly'}.get(honor[1],'summary')
        try:body=manager.honor.text(kind)
        except Exception:body='명예훈장 기록을 아직 읽지 못했습니다. 잠시 후 다시 확인해 주세요.'
        stats=text.replace(' ','').startswith('통계') and kind=='summary'
        if stats:
            try:
                from .stats import kakao_text
                body=kakao_text(manager)
            except Exception:pass
            # 2026-11-13 user: 명예훈장 is one entry with its own 일별/월별/연별.
            choices=[('최근 5일','전투 기록'),('명예훈장','명예훈장'),('메뉴','메뉴')]
        else:
            choices=[('일별','명예훈장 일별'),('월별','명예훈장 월별'),('연별','명예훈장 연별'),('통계','통계'),('메뉴','메뉴')]
        return {'version':'2.0','template':{'outputs':[{'simpleText':{'text':body[:990]}}],
                'quickReplies':[{'label':l,'action':'message','messageText':t} for l,t in choices]}}
    if re.fullmatch(r'전투\s*기록|자원\s*기록|전투\s*·\s*자원\s*기록',text):
        # 2026-11-13 user: Arena / Dimension Arena results and energy per account.
        try:
            from .stats import kakao_days
            body=kakao_days(manager)
        except Exception:body='기록을 읽지 못했습니다. 잠시 후 다시 확인해 주세요.'
        choices=[('통계','통계'),('메뉴','메뉴')]
        return {'version':'2.0','template':{'outputs':[{'simpleText':{'text':body[:990]}}],
                'quickReplies':[{'label':l,'action':'message','messageText':t} for l,t in choices]}}
    if text=='기록·설정 메뉴':
        return branch('기록·설정','필요한 항목을 선택하세요.',[('최근 요청 결과','결과 조회'),('통계','통계'),('충전 내역','충전 내역'),('아메리아 조회','아메리아 조회'),('전체 관리','전체 관리 메뉴'),('설정','설정 메뉴'),('메뉴','메뉴')])
    if text=='시험의탑 메뉴':
        return branch('시험의탑','계정을 선택하세요. 전체 버튼은 모든 계정에 한 번에 요청합니다.',[(f'{n}번 시험의탑',f'{n}번 시험의탑 메뉴') for n in numbers]+
                      [('전체 노말','전체 시험의탑 노말 시작'),('전체 하드','전체 시험의탑 하드 시작'),('전체 중지','전체 시험의탑 중지'),('홈','홈')])
    tower_menu=re.fullmatch(r'([123])\s*번\s*시험의탑 메뉴',text)
    if tower_menu:
        from .channel_menu import account_branch
        return account_branch(tower_menu[1],'시험의탑')
    if text in {'재로그인 메뉴','재로그인'}:   # 2026-12-05 17:3x: home button, opens the account choice only
        from .channel_menu import relogin_menu
        return relogin_menu(manager.workers if manager is not None else None)
    if text=='날개소모 메뉴':
        return branch('아레나 날개소모','선택 계정의 날개를 소모하고 진행하던 던전을 이어서 진행합니다. 진행하던 던전이 없으면 메인 화면으로 돌아와 자동 관리합니다. 직접 일시정지한 계정은 재개가 필요합니다.',
            [(f'{n}번 날개소모',f'{n}번 날개소모') for n in numbers]+[('홈','홈')])
    group=re.fullmatch(r'([123])\s*번\s*(관리|충전|전투)\s*메뉴',text)
    if group:
        w=commands.worker('account'+group[1])
        if w.account.get('activity_mode')=='world_arena_only':
            return branch(group[1]+'번 · 월드아레나 전용','월드아레나만 실행합니다.',
                [('월드아레나',group[1]+'번 월드아레나 현황'),('관리 재개',group[1]+'번 재개'),
                 ('일시정지',group[1]+'번 일시정지'),('게임 화면',group[1]+'번 화면'),
                 ('재로그인',group[1]+'번 재로그인')])   # 2026-12-05 17:3x
        if group[2]=='관리' and w.account.get('observation_only'):
            return branch(group[1]+'번 · 관리 제어','현재 관찰 전용입니다. 재개·일시정지는 화면 관찰을 제어하며 전투를 시작하지 않습니다.',
                [('관리 재개',group[1]+'번 재개'),('관리 일시정지',group[1]+'번 일시정지'),
                 ('월드아레나 제어',group[1]+'번 월드아레나 현황'),('재로그인',group[1]+'번 재로그인'),
                 ('뒤로',group[1]+'번 현황')])
        # 2026-11-18: the charge branch shows the crystal policy of this manager.
        return account_branch(group[1],group[2],cfg=getattr(manager,'cfg',None))
    if text=='전체 관리 메뉴':
        return branch('전체 관리','일시정지: 현재 작업 정산 후 메인 복귀. 긴급정지는 즉시 입력 차단.',[('전체 재개','전체 재개'),('전체 정산 후 정지','전체 일시정지'),('뒤로','기록·설정 메뉴')])
    if text=='설정 메뉴':
        return branch('설정','무료 채널 조회 설정',[('자동 시작','자동 시작 현황'),('설정 확인','설정'),('보고 간격','보고 간격'),('이전','전체 관리 메뉴'),('홈','홈')])
    if text=='결과 메뉴':
        return branch('결과·알림','요청 결과를 확인하세요.',[('명령 결과','결과 조회'),('알림','알림 확인'),
            ('대기 취소','대기 명령 취소'),('홈','홈')])
    dungeon_menu=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*던전(?:\s*(?:변경|메뉴))?',text)
    if dungeon_menu:
        commands.worker('account'+dungeon_menu[1])
        from .dungeons import menu as dungeon_choices
        return dungeon_choices(dungeon_menu[1])
    if text in {'편의 메뉴','편의메뉴','기능','기능 목록'}:return menu()
    if text in {'전체 일시정지','전체 재개'}:
        action='일시정지' if text=='전체 일시정지' else '재개'
        results=[]
        for worker in manager.workers:
            try:
                reply=commands.handle(owner, worker.id.removeprefix('account')+'번 '+action)
                results.append('\n'.join(o.get('simpleText',{}).get('text') or o.get('textCard',{}).get('description','') for o in reply['template']['outputs']) if isinstance(reply,dict) else reply)
            except ValueError as exc:results.append(worker.name+': '+str(exc))
        return branch('전체 계정 요청 접수','\n\n'.join(results) or '연결된 계정이 없습니다.',[('결과 조회','결과 조회'),('전체 현황','현황')])
    if text=='대기 명령 취소':
        result=commands.db.execute("UPDATE commands SET status='cancelled',detail='사용자가 실행 전 취소했습니다' WHERE owner=? AND status='queued'",(owner,))
        return f'대기 명령 {result.rowcount}건을 취소했습니다. 이미 시작한 작업은 취소하지 않습니다.'
    match=re.fullmatch(r'보고\s*간격(?:\s+(\d+)\s*분?)?',text)
    if match:
        if not match[1]:return f"현재 보고 갱신 간격: {getattr(manager,'report_interval',15)}분\n변경 예: 보고 간격 5분 / 보고 간격 15분\n무료 채널 조회용 갱신이며 자동 메시지 발송 간격이 아닙니다."
        manager.save_report_interval(int(match[1]))
        return f'보고 갱신 간격을 {int(match[1])}분으로 저장했습니다. 무료 채널 조회 방식이 유지됩니다.'
    if text in {'설정','설정 확인'}:
        lines=['관리 설정',f"보고 갱신: {getattr(manager,'report_interval',15)}분",'무료 채널 조회 · 개인 채팅 보고 비활성화']
        for w in manager.workers:
            c=w.account.get('recharge',{})
            count=str(c['max_count'])+'회' if c.get('max_count') is not None else '별도 한도 없음'
            crystals=str(c['max_crystals'])+'개' if c.get('max_crystals') is not None else '별도 한도 없음'
            lines.append(f"{w.name}: 자동 충전 {'사용' if c.get('enabled') else '중지'} · 구매 한도 {count} · 크리스탈 한도 {crystals}")
        return '\n'.join(lines)
    match=re.fullmatch(r'(?:([123])\s*번\s*)?충전\s*내역',text)
    if match:
        workers=[commands.worker('account'+match[1])] if match[1] else manager.workers
        lines=[]
        for w in workers:
            s=w.status()
            lines.append(f"{w.name}: 현재 구매 집계 {s['purchase_count']}회 · 크리스탈 {s['crystals']:,}개 (미확인 포함)")
            with manager.store.lock:
                rows=manager.store.db.execute("SELECT created,cost,status FROM operations WHERE account=? AND kind='purchase' ORDER BY created DESC LIMIT 5",(w.id,)).fetchall()
            for stamp,cost,status in rows:
                stamp=datetime.fromisoformat(stamp).astimezone(ZoneInfo('Asia/Seoul')).strftime('%m/%d %H:%M:%S')
                label={'confirmed':'완료','pending':'확인 중','uncertain':'결과 확인 필요','cancelled':'취소'}.get(status,status)
                lines.append(f'{stamp} · {cost}개 · {label}')
            if not rows:lines.append('구매 기록 없음')
        return '\n'.join(lines) or '연결된 계정이 없습니다.'
    match=re.fullmatch(r'([123])\s*번\s*(화면|스크린샷)',text)
    if match:
        w=commands.worker('account'+match[1])
        server=getattr(manager,'skill_server',None); connector=getattr(manager,'connector',None)
        if not server or not connector or not connector.online:return '이미지 연결이 준비되지 않았습니다. 현황에서 상태를 확인해 주세요.'
        requested=hasattr(w,'capture_for_report')
        if requested:w.capture_for_report()
        s=w.status();snapshot=w.last_image
        if snapshot is None:
            if requested:
                from .channel_menu import branch
                return branch(w.name+' · 화면 갱신 대기','게임 창을 확인 중입니다. PC 조작 중이거나 다른 입력이 진행 중이면 잠시 후 새로고침해 주세요.',
                    [('화면 새로고침',text),('계정 현황',match[1]+'번 현황')])
            return w.name+': 아직 관찰 화면이 없습니다.'
        stamp=s.get('image_seen') or s.get('last_seen');age=max(0,int(time.time()-stamp)) if stamp else None
        description=w.name+' · 마지막 관찰 화면'+(f' · {age}초 전' if age is not None else ' · 확인 시각 없음')
        path=Path(manager.cfg['data_dir'])/'reports'/(uuid.uuid4().hex+'.png');path.parent.mkdir(parents=True,exist_ok=True)
        snapshot.copy().save(path)
        url=server.publish_image(path,connector.public_url(manager.cfg['remote_control']))
        return {'version':'2.0','template':{'outputs':[{'simpleImage':{'imageUrl':url,'altText':description}},{'simpleText':{'text':description}}],
            'quickReplies':[{'label':a,'action':'message','messageText':b} for a,b in [('화면 새로고침',text),('뒤로',match[1]+'번 현황')]]}}
    return UNHANDLED
