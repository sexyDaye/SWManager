"""Small menus with explicit start buttons. Opening a menu never starts a task."""
from .reports import readable_summary,summary_lines


def actions(reply):
    """All visible actions, in display order, for menus and contract checks."""
    template=reply['template'];buttons=[]
    for output in template.get('outputs',[]):
        for card in output.values():
            if isinstance(card,dict):buttons.extend(card.get('buttons',[]))
    return buttons+template.get('quickReplies',[])


def branch(title, description, items):
    primary=[];secondary=[]
    for label,text in items:
        item={'label':label,'action':'message','messageText':text}
        if len(primary)<3 and label not in {'뒤로','홈','메뉴','다음 지역','이전 지역','이전'}:primary.append(item)
        else:secondary.append(item)
    return {'version':'2.0','template':{'outputs':[{'textCard':{'title':title,
        'description':description,'buttons':primary}}],'quickReplies':secondary}}


def region_choices(number,lookup=False):
    """Six regions in two stacked cards; each card has three visible buttons."""
    from .dimension import REGIONS
    rows=list(REGIONS.values());outputs=[]
    for index in range(2):
        buttons=[{'label':name if lookup else name+' 30회','action':'message',
                  'messageText':f'{number}번 차원 {name} '+('드롭' if lookup else '시작')}
                 for name,_ in rows[index*3:index*3+3]]
        title=f'{number}번 · 차원던전 '+('획득 룬' if lookup else '지역 선택')
        description=('저장된 룬 정보를 볼 지역을 선택하세요.' if lookup else
                     '6개 지역 · 5단계 고정 · 기존 덱으로 30회\n현재 작업 정리 후 선택한 지역을 시작합니다.') if index==0 else '지역 4~6 / 전체 6개'
        outputs.append({'textCard':{'title':title,'description':description,'buttons':buttons}})
    choices=([('전투 선택',f'{number}번 차원 전투 메뉴')] if lookup else [('전체 지역 순환',f'{number}번 차원 순환 시작')])+[('뒤로',f'{number}번 차원 메뉴')]
    return {'version':'2.0','template':{'outputs':outputs,'quickReplies':[
        {'label':label,'action':'message','messageText':text} for label,text in choices]}}


# 2026-11-30 UI 정리: 홈 안내를 한 문장씩 줄로 나눠 짧게 (버튼·명령 문구는 그대로).
HOME_TEXT='관리할 계정을 선택하세요.\n\n아래 "전체" 버튼은 세 계정에 한 번에 요청합니다.\n· 일반·차원·월드아레나 날개 소모\n· 탐색 8시간 (입력: 전체 탐색 8시간 시작)'


def home(workers=None):
    numbers=[w.id.removeprefix('account') for w in workers] if workers is not None else ['1','2','3']
    shared=[('전체현황','현황'),('전체 일반아레나','전체 일반아레나 시작'),
            ('전체 차원아레나','전체 차원아레나 시작'),('전체 월드아레나','전체 월드아레나 시작'),
            ('전체 탐색 8시간','전체 탐색 8시간 시작'),   # 2026-11-28: the batch chip row the user uses
            ('재로그인','재로그인 메뉴'),   # 2026-12-05 17:3x
            ('통계','통계'),('기록·설정','기록·설정 메뉴')]
    if len(numbers)==3:
        reply=branch('계정 선택',HOME_TEXT,
            [(n+'번 관리',n+'번 현황') for n in numbers]+shared)
    else:
        reply=branch('서머너즈 관리',HOME_TEXT,
            shared[:1]+[(n+'번 관리',n+'번 현황') for n in numbers]+shared[1:])
    # Kakao shows at most 3 cards per reply: World Boss and the 8-hour exploration share one card (2026-11-28).
    reply['template']['outputs'].extend(branch('월드보스 · 탐색 8시간 · 전체 계정','월드보스 · 자동배치, 오늘 남은 횟수만 (최대 3회)\n탐색 · 진행 중이면 시간만 확인, 번개 부족 시 크리스탈 150 1회만',
        [('전체 월드보스 시작','전체 월드보스 시작'),('전체 탐색 8시간 시작','전체 탐색 8시간 시작')])['template']['outputs'])
    reply['template']['outputs'].extend(branch('챌린지 · 연속 진행','중지나 다른 작업 요청까지 계속 진행\n랭킹전 전적과 따로 집계',
        [('전체 챌린지 시작','전체 챌린지 시작'),('전체 챌린지 중지','전체 챌린지 중지')])['template']['outputs'])
    return reply


RELOGIN_TEXT='폰 로그인으로 PC 게임이 튕겼을 때\n만료 확인 → 이 계정 선택 → 광고 닫기 → 관리 재개'


def relogin_card(number):
    """2026-12-05: one visible '재로그인' button for an account (swmanager/relogin.py)."""
    return branch(f'{number}번 · 재로그인',RELOGIN_TEXT,[('재로그인',f'{number}번 재로그인')])


def relogin_menu(workers=None):
    """Home → '재로그인': pick the account. Opening it never starts anything."""
    numbers=[w.id.removeprefix('account') for w in workers] if workers is not None else ['1','2','3']
    names={w.id.removeprefix('account'):str(getattr(w,'account',{}).get('summoner_name') or '') for w in workers or []}
    return branch('재로그인 · 계정 선택',RELOGIN_TEXT+'\n로그인 상태면 아무것도 누르지 않습니다.',
        [(f'{n}번 {names.get(n) or ""}'.strip()+' 재로그인',f'{n}번 재로그인') for n in numbers]+[('홈','홈')])


def account_branch(number, kind, cfg=None):
    back=[('뒤로',f'{number}번 현황')]
    if kind=='시험의탑':
        return branch(f'{number}번 · 시험의탑','기존 덱으로 10층씩 진행합니다. 노말 완료 후 하드로 이어갑니다.',
            [('노말→하드',f'{number}번 시험의탑 전체 시작'),('하드만',f'{number}번 시험의탑 하드 시작'),('노말만',f'{number}번 시험의탑 노말 시작'),('시탑 중지',f'{number}번 시험의탑 중지')]+back)
    if kind=='전투':
        reply=branch(f'{number}번 · 전투 선택','어떤 전투를 할까요? 시작을 선택하면 현재 전투와 보상을 정리한 뒤 이동해요.',
            [('아메리아 축복 모드',f'{number}번 아메리아 모드'),('일반 던전 · 30회',f'{number}번 던전 변경'),
             ('차원던전',f'{number}번 차원 메뉴'),
             ('시험의탑',f'{number}번 시험의탑 메뉴'),('레이드 5단계 · 30회',f'{number}번 레이드 5단계 시작'),('아레나 날개 소모',f'{number}번 날개소모'),
             ('차원 아레나',f'{number}번 차원아레나'),
             ('월드아레나',f'{number}번 월드아레나 현황')]+back)
        reply['template']['outputs'].extend(branch('월드보스 · 하루 3회','자동배치 · 부족 시 번개100 / 크리스탈30 충전',
            [('월드보스 메뉴',f'{number}번 월드보스 메뉴')])['template']['outputs'])
        reply['template']['outputs'].extend(branch('월드아레나 챌린지','중지 또는 다른 요청까지 연속 진행',
            [('챌린지 메뉴',f'{number}번 챌린지 현황')])['template']['outputs'])
        return reply
    if kind=='관리':
        reply=branch(f'{number}번 · 관리 제어','정지하면 현재 작업을 마무리하고 마을로 돌아갑니다.',
            [('관리 재개',f'{number}번 재개'),('정산 후 정지',f'{number}번 일시정지'),('같은 던전 재시작',f'{number}번 던전 재시작'),
             ('번개 충전',f'{number}번 충전 메뉴')]+back)
        # 2026-12-05 17:3x user: "카톡에 재로그인 버튼을 만들어놔야지" — its own visible card, not a folded chip.
        reply['template']['outputs'].extend(relogin_card(number)['template']['outputs'])
        return reply
    from .crystal_policy import allowed as crystal_allowed
    if not crystal_allowed(cfg):
        return branch(f'{number}번 · 번개 충전','크리스탈 사용 안 함 설정입니다. 번개는 자연 회복으로 진행하고, 50 이상이면 던전을 자동 재개합니다.',
            [('충전 내역',f'{number}번 충전 내역')]+back)
    return branch(f'{number}번 · 번개 충전','크리스탈 90개로 번개 300개를 1회 충전합니다.',
        [('300개 충전 · 90개',f'{number}번 번개충전'),('충전 내역',f'{number}번 충전 내역')]+back)


def account_menu(worker):
    s=worker.status();n=s['id'].removeprefix('account');c=readable_summary(s)
    lines=summary_lines(c)+['',c['seen']]
    main=[('전투 선택',f'{n}번 전투 메뉴'),('관리 · 재개/정지',f'{n}번 관리 메뉴'),('게임 화면',f'{n}번 화면')]
    more=[('새로고침',f'{n}번 현황'),('메뉴','메뉴')]
    more.insert(0,('월드아레나',f'{n}번 월드아레나 현황'))
    more.insert(0,('챌린지',f'{n}번 챌린지 현황'))
    if getattr(worker,'account',{}).get('activity_mode')=='world_arena_only':
        main=[('월드아레나',f'{n}번 월드아레나 현황'),('관리 재개',f'{n}번 재개'),('게임 화면',f'{n}번 화면')]
        more=[('일시정지',f'{n}번 일시정지'),('새로고침',f'{n}번 현황'),('전체 현황','현황')]
    if s.get('observation_only'):
        main=[('전투 선택',f'{n}번 전투 메뉴'),('관리 제어',f'{n}번 관리 메뉴'),('월드아레나 제어',f'{n}번 월드아레나 현황')]
        more=[('게임 화면',f'{n}번 화면'),('새로고침',f'{n}번 현황'),('전체 현황','현황'),('메뉴','메뉴')]
    more.insert(0,('재로그인',f'{n}번 재로그인'))   # 2026-12-05 17:3x: first chip in every mode
    more.append(('아메리아 조회', f'{n}번 아메리아 조회'))
    return {'version':'2.0','template':{'outputs':[{'textCard':{'title':c['name']+' · '+c['badge'],
        'description':'\n'.join(x for x in lines),'buttons':[
            {'label':label,'action':'message','messageText':text} for label,text in main]}}],
        'quickReplies':[{'label':label,'action':'message','messageText':text} for label,text in more]}}
