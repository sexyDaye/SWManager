"""Kakao chatbot skill receiver. Not a reader of My Chatroom messages.

Bind to loopback and publish only this endpoint through a configured HTTPS
reverse proxy. Authenticate both the endpoint secret and the owner bot-user ID.
"""
import hmac,json,re,secrets,sqlite3,threading,time,logging
import urllib.request,urllib.parse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from .dungeons import SUPPORTED_DUNGEONS

def skill_response(text, menu=True):
    if isinstance(text,dict) and (text.get("useCallback") or 'template' in text):return text
    template={'outputs': ([{'basicCard':text}] if isinstance(text,dict) else [{'simpleText':{'text':text[:1000]}}])}
    if menu:
        choices=[('전체현황','현황'),('메뉴','메뉴')]
        template['quickReplies']=[{'label':label,'action':'message','messageText':command} for label,command in choices]
    return {'version':'2.0','template':template}

def parse_command(text):
    # 2026-12-05 user: "차라리 카톡에다가 재로그인기능을 구현해줄래" (swmanager/relogin.py, design 10·19).
    relogin=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(?:재\s*로그인|다시\s*로그인|로그인)(?:\s*(?:하기|해\s*줘|시작|후\s*(?:관리\s*)?재개))?',text.strip())
    if relogin:return 'account'+relogin[1],'relogin'
    # 2026-11-28: owner request '탐색 8시간 시작' (one IV purchase granted, design 06).
    explore=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(?:8\s*시간\s*)?탐색(?:\s*전투)?(?:\s*8\s*시간)?(?:\s*(?:시작|진행|재시작|돌리기|돌려\s*줘|해\s*줘))?',text.strip())
    if explore:return 'account'+explore[1],'exploration:start'
    swc=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(?:SWC|swc)(?:\s*스페셜\s*배틀)?(?:\s*(시작|계속|중지))?',text.strip())
    if swc:return 'account'+swc[1],'swc:stop' if swc[2]=='중지' else 'swc:start'
    challenge=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(?:월드\s*아레나\s*)?챌린지(?:\s*(시작|계속|중지))?',text.strip())
    if challenge:return 'account'+challenge[1],'challenge:stop' if challenge[2]=='중지' else 'challenge:start'
    boss=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*월드\s*보스(?:\s*(?:3(?:회|판)|일일))?(?:\s*(시작|진행|중지))?',text.strip())
    if boss:return 'account'+boss[1],'world_boss:stop' if boss[2]=='중지' else 'world_boss'
    blessing=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*아메리아(?:\s*축복)?\s*(죽던|용던|거던|종료|모드\s*해제)(?:\s*시작)?',text.strip())
    if blessing:
        return 'account'+blessing[1],'blessing:'+{'죽던':'death','용던':'dragon','거던':'giant','종료':'stop','모드해제':'off'}[blessing[2].replace(' ','')]
    raid=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(?:이계\s*)?레이드(?:\s*5\s*단계)?(?:\s*30(?:회|판))?(?:\s*(?:변경|전환|시작))?',text.strip())
    if raid:return 'account'+raid[1],'dungeon:raid'
    scan=re.fullmatch(r'([123])\s*번\s*차원(?:홀|던전)?\s*화면\s*수집\s*시작',text.strip())
    if scan:return 'account'+scan[1],'dimension:scanall'
    dimension=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*차원(?:홀|던전)?\s*(순환|전체|카르잔|엘루니아|루메르|칼데룬|세이크리온|인페라스|중지)(?:\s*(?:시작|30회))?',text.strip())
    if dimension:
        from .dimension import normalize
        return 'account'+dimension[1], 'dimension:'+('stop' if dimension[2]=='중지' else normalize(dimension[2]))
    follow=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(?:시험의\s*탑|시탑)\s*(노말|하드|전체)\s*이어서',text.strip())
    if follow:return 'account'+follow[1],'tower:continue:'+{'노말':'normal','하드':'hard','전체':'both'}[follow[2]]
    stopped=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(?:시험의\s*탑|시탑)(?:\s*(?:노말|하드))?\s*중지',text.strip())
    if stopped:return 'account'+stopped[1],'tower:stop'
    tower=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(?:시험의\s*탑|시탑)(?:\s*(노말|하드|전체|노말하드))?(?:\s*(?:시작|진행))?',text.strip())
    if tower:return 'account'+tower[1],'tower:'+{'노말':'normal','하드':'hard'}.get(tower[2],'both')
    darena=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*차원\s*아레나(?:\s*(?:날개\s*소모|시작))?',text.strip())
    if darena:return 'account'+darena[1],'dimension_arena'
    arena=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*날개\s*소모',text.strip())
    if arena:return 'account'+arena[1],'arena'
    # The source dungeon is descriptive; only the requested destination is
    # dispatched to this account's existing verified navigation transaction.
    converted=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(거던|용던|죽던|강철|강던|심판|심던)\s*에서\s*(거던|용던|죽던|강철|강던|심판|심던)(?:\s*으로)?(?:\s*(?:변경|전환|시작))?',text.strip())
    if converted:
        from .dungeons import normalize
        return 'account'+converted[1], 'dungeon:'+normalize(converted[3])
    extra=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(강철(?:의\s*던전)?|강던|심판(?:의\s*던전)?|심던)(?:\s*(?:12\s*층|심연\s*Hard|심연\s*하드|하드))?(?:\s*30(?:회|판))?(?:\s*(?:변경|전환|시작))?',text.strip(),re.I)
    if extra:
        from .dungeons import normalize
        return 'account'+extra[1],'dungeon:'+normalize(extra[2])
    dungeon=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(거던|용던|죽던|거인의\s*던전|용의\s*던전|죽음의\s*던전)(?:\s*(?:심연\s*Hard|심연\s*하드|하드))?(?:\s*30(?:회|판))?(?:\s*(?:변경|전환|시작))?',text.strip(),re.I)
    if dungeon:
        from .dungeons import normalize
        return 'account'+dungeon[1], 'dungeon:'+normalize(dungeon[2])
    match=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(번개\s*구매|(?:에너지|번개)\s*충전|(?:던전\s*)?재시작)',text.strip())
    if not match:
        control=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(재개|일시정지)',text.strip())
        if control:return 'account'+control[1], 'resume' if control[2]=='재개' else 'pause'
    if not match:raise ValueError('요청을 이해하지 못했습니다. 메뉴에서 계정과 작업을 선택해 주세요. 예: 1번 현황 / 1번 차원 메뉴 / 결과 조회')
    return 'account'+match[1], 'restart' if '재시작' in match[2] else 'purchase'

def command_label(action):
    if action.startswith('swc:'):return 'SWC 스페셜배틀 · '+('현재 경기 후 중지' if action.endswith(':stop') else '오늘 20판까지 진행 후 일반 관리')
    if action.startswith('challenge:'):return '챌린지 · '+('현재 경기 후 중지' if action.endswith(':stop') else '중지/다른 요청까지 연속 진행')
    if action=='world_boss':return '월드보스 · 오늘 남은 횟수 / 최대 3회'
    if action=='relogin':return '재로그인 · 만료 확인 → 계정 선택 → 광고 닫기 → 관리 재개'
    if action=='exploration:start':return '탐색전투 8시간 시작 · 번개 부족 시 크리스탈 150(1회만)'
    if action=='world_boss:stop':return '월드보스 · 현재 판 종료 후 중지'
    if action.startswith('blessing:'):return '아메리아 축복 모드 · '+{'death':'죽던','dragon':'용던','giant':'거던','stop':'소진 종료','off':'일반 관리'}.get(action.split(':')[1],'')
    if action=='dimension:scanall':return '차원던전 룬 정보 수집'
    if action.startswith('dimension:'):
        from .dimension import REGIONS
        key=action.split(':',1)[1]
        return '차원던전 '+({'all':'전체 순환','stop':'관리 중지'}.get(key) or REGIONS.get(key,(key,''))[0]+' 30회')
    if action.startswith('dungeon:'):
        from .dungeons import label
        return label(action.split(':',1)[1])
    if action.startswith('tower:'):return '시험의탑 '+{'normal':'노말','hard':'하드','both':'노말→하드','stop':'중지'}.get(action.rsplit(':',1)[1],'진행')
    return {'purchase':'번개 충전','restart':'던전 재시작','pause':'관리 일시정지','resume':'관리 재개','arena':'아레나 날개 소모',
            'dimension_arena':'차원 아레나 날개 소모'}.get(action,'작업')

class RemoteCommands:
    def __init__(self,manager,path):
        self.manager=manager;self.lock=threading.RLock()
        self.db=sqlite3.connect(path,check_same_thread=False,isolation_level=None)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS commands(id TEXT PRIMARY KEY, owner TEXT, account TEXT, action TEXT, expires REAL, status TEXT, detail TEXT)')
        self.db.execute("UPDATE commands SET status='uncertain',detail='프로그램이 종료되어 결과 확인이 필요합니다' WHERE status='running'")
        self.db.execute("UPDATE commands SET status='cancelled',detail='실행확인 방식이 종료되어 취소되었습니다' WHERE status='confirm'")
        self.stop=threading.Event()
        self.callbacks={}
        for worker in manager.workers:
            boss=getattr(worker,'world_boss',None)
            if boss and boss.active:
                cid=boss.task.get('id')
                if cid and self.db.execute("SELECT 1 FROM commands WHERE id=? AND account=? AND action='world_boss' AND status='uncertain'",(cid,worker.id)).fetchone():
                    self.db.execute("UPDATE commands SET status='running',detail='기존 월드보스 요청 이어서 처리' WHERE id=?",(cid,))
                    boss.callback=self.finish
            activity=getattr(worker,'activity',None)
            exploration=getattr(worker,'exploration_cycle',None)
            req=exploration.pending_request() if exploration and hasattr(exploration,'pending_request') else None
            if req and self.db.execute("SELECT 1 FROM commands WHERE id=? AND account=? AND action='exploration:start' AND status='uncertain'",(req['id'],worker.id)).fetchone():
                # 2026-11-28: a stored '탐색 8시간' request survives a restart with its result callback.
                exploration.request_callback=self.finish
                self.db.execute("UPDATE commands SET status='running',detail='저장된 탐색 8시간 요청 이어서 처리' WHERE id=?",(req['id'],))
            darena=getattr(worker,'dimension_arena',None)
            if darena and darena.active:
                cid=darena.task.get('id')
                if cid and self.db.execute("SELECT 1 FROM commands WHERE id=? AND account=? AND action='dimension_arena' AND status='uncertain'",(cid,worker.id)).fetchone():
                    darena.callback=self.finish
                    self.db.execute("UPDATE commands SET status='running',detail='저장된 차원 아레나 진행·결과 관찰 문맥 복구' WHERE id=?",(cid,))
            if activity and activity.active:
                cid=activity.task.get('id')
                if cid and self.db.execute("SELECT 1 FROM commands WHERE id=? AND account=? AND status='uncertain'",(cid,worker.id)).fetchone():
                    activity.callback=self.finish
                    self.db.execute("UPDATE commands SET status='running',detail='저장된 메인 복귀 작업 관찰 문맥 복구' WHERE id=?",(cid,))
            exploration=getattr(worker,'exploration_cycle',None)
            if (exploration and exploration.active and exploration.task.get('owner_ticket_id')
                    and not worker.store.flag(worker.id,'manual_pause') and not worker.emergency.is_set()
                    and not worker.store.unresolved(worker.id) and not (activity and activity.active)):
                task=exploration.task;cid=task['owner_ticket_id']
                row=self.db.execute("SELECT action FROM commands WHERE id=? AND account=? AND status='uncertain'",
                                    (cid,worker.id)).fetchone()
                target=worker.store.flag(worker.id,'dungeon_change_pending')
                if (row and row[0]=='dungeon:'+str(target) and target in SUPPORTED_DUNGEONS
                        and not task.get('operation')
                        and (not task.get('purchase_sent') or task.get('recharge_checked'))):
                    worker.resume(allow_dungeon=True)
                    worker.remote_ticket={'id':cid,'action':row[0],'phase':'requested',
                        'channel_repeat':True,'expires':time.monotonic()+300,'callback':self.finish}
                    task.pop('owner_clock',None);exploration.save()
                    self.db.execute("UPDATE commands SET status='running',detail='탐색전투 정리 뒤 기존 던전 요청 이어가기' WHERE id=?",(cid,))
            dimension=getattr(worker,'dimension_cycle',None)
            if dimension and dimension.task.get('inspect_only'):
                cid=dimension.task.get('command_id') or (activity.task.get('id') if activity and activity.task.get('goal')=='dimension:scanall' else None)
                if cid and self.db.execute("SELECT 1 FROM commands WHERE id=? AND account=? AND action='dimension:scanall' AND status IN ('uncertain','succeeded')",(cid,worker.id)).fetchone():
                    dimension.request=(cid,self.finish)
                    if dimension.active:
                        dimension.task['command_id']=cid;dimension.save()
                        self.db.execute("UPDATE commands SET status='running',detail='드롭 정보 수집 화면 관찰 중' WHERE id=?",(cid,))
                    elif dimension.task.get('phase')=='exited':dimension.finish_scan()
        # Reattach only an exact persisted nonfinancial tower job. This does
        # not resume an account or repeat a battle start.
        for worker in manager.workers:
            tower=getattr(worker,'tower_cycle',None)
            if not tower or not tower.active:continue
            cid=tower.task.get('command_id')
            if not cid:
                rows=self.db.execute("SELECT id FROM commands WHERE account=? AND action=? AND status='uncertain'",(worker.id,'tower:'+tower.task.get('target','both'))).fetchall()
                if len(rows)==1:
                    cid=rows[0][0];tower.task['command_id']=cid;tower.save()
            if cid and self.db.execute("SELECT 1 FROM commands WHERE id=? AND account=? AND action LIKE 'tower:%' AND status='uncertain'",(cid,worker.id)).fetchone():
                tower.request=(cid,self.finish)
                self.db.execute("UPDATE commands SET status='running',detail='저장된 시험의탑 관찰 문맥 복구' WHERE id=?",(cid,))
    def worker(self,account):
        worker=next((w for w in self.manager.workers if w.id==account),None)
        if worker is None:raise ValueError('해당 계정은 활성화·연결되어 있지 않습니다')
        return worker
    def queue_command(self,owner,account,action):
        """Admit one request; individual and batch commands share all guards."""
        with self.lock:
            worker=self.worker(account)
            challenge=getattr(worker,'challenge',None)
            if (action=='challenge:start' and challenge and challenge.active and not challenge.task.get('stop_requested')
                    and (challenge.task.get('phase')=='entry' or challenge.thread and challenge.thread.is_alive())):return worker,False
            if action=='challenge:stop':
                self.db.execute("UPDATE commands SET status='cancelled',detail='챌린지 중지 요청' WHERE account=? AND action='challenge:start' AND status='queued'",(account,))
            if self.manager.emergency.is_set() and action!='resume':raise ValueError('관리자 긴급정지 중입니다. 계정 재개 또는 전체 재개를 먼저 요청해 주세요.')
            if action=='purchase':
                from .crystal_policy import allowed as crystal_allowed
                if not crystal_allowed(worker.cfg):
                    raise ValueError('크리스탈 사용 안 함 설정이라 번개 충전 요청은 실행하지 않습니다. 번개는 자연 회복 후 50 이상이면 던전이 자동 재개됩니다.')
                worker.rec.validate_live(worker.account.get('sale_conditions_confirmed'),True)
            now=time.time()
            boss=getattr(worker,'world_boss',None)
            activity=getattr(worker,'activity',None)
            if action=='world_boss' and (boss and boss.active or activity and activity.active and activity.task.get('goal')=='world_boss'):
                return worker,False
            if action=='world_boss' and boss and boss.daily()['played']>=3:return worker,False
            if action=='world_boss:stop':
                self.db.execute("UPDATE commands SET status='cancelled',detail='월드보스 중지 요청으로 예약 취소' WHERE account=? AND action='world_boss' AND status='queued'",(account,))
            # Arena controls in Kakao and the local dashboard share one active
            # request per account, even though their admission owners differ.
            recent=self.db.execute("SELECT status FROM commands WHERE (owner=? OR ? IN ('arena','dimension_arena','world_boss','challenge:start','challenge:stop','swc:start','swc:stop','exploration:start')) AND account=? AND action=? AND (status IN ('queued','running') OR (status='succeeded' AND expires>?)) ORDER BY expires DESC LIMIT 1",(owner,action,account,action,now+290)).fetchone()
            if recent and not (action.startswith(('challenge:','swc:')) and recent[0]=='succeeded'):return worker,False
            # Old activity uncertainties expire; uncertain purchases always block.
            pending=self.db.execute("SELECT action FROM commands WHERE account=? AND (status IN ('queued','running') "
                                    "OR (status='uncertain' AND (action='purchase' OR expires>?)))",(account,now-3600)).fetchall()
            activities=('tower:','dungeon:','dimension:','blessing:','challenge:','swc:')
            switching=action.startswith(activities) or action in {'arena','dimension_arena','world_boss'}
            # 2026-11-28: '탐색 8시간' is admitted beside a running Arena / World Boss / World Arena request
            # (it waits for them inside the worker) and does not block a later activity change.
            independent=action=='exploration:start'
            switchable=all(a.startswith(activities) or a in {'arena','dimension_arena','world_boss','exploration:start'} for a, in pending)
            # 2026-12-05: '재로그인' is admitted beside other requests (a logged-out game is what blocks them);
            # an uncertain purchase still refuses it.
            independent=independent or action=='relogin'
            if (action not in {'pause','resume','tower:stop','world_boss:stop','challenge:stop','swc:stop'} and pending
                    and not (switching and switchable) and not (independent and all(a!='purchase' for a, in pending))):
                raise ValueError('해당 계정에 처리 중이거나 결과 확인이 필요한 명령이 있습니다')
            if switching and switchable:
                self.db.execute("UPDATE commands SET status='cancelled',detail='더 최근 활동 변경 요청으로 실행 전 취소' WHERE account=? AND status='queued' AND (action LIKE 'tower:%' OR action LIKE 'dungeon:%' OR action LIKE 'dimension:%' OR action LIKE 'blessing:%' OR action LIKE 'challenge:%' OR action LIKE 'swc:%' OR action IN ('arena','dimension_arena','world_boss'))",(account,))
            cid=secrets.token_hex(6)
            self.db.execute('INSERT INTO commands VALUES(?,?,?,?,?,?,?)',(cid,owner,account,action,now+300,'queued',''))
            return worker,True
    def handle(self,owner,text,callback_url=None):
        started=time.perf_counter()
        with self.lock:
            self.last_lock_wait=time.perf_counter()-started
            from .channel_tools import handle, UNHANDLED
            convenience=handle(self,owner,text)
            if convenience is not UNHANDLED:return convenience
            # 2026-11-24 user item 5: emergency state reset ('1번 상태 리셋', '전체 상태 리셋').
            reset=re.fullmatch(r'(?:([123])\s*번(?:\s*계정)?|전체)\s*상태\s*리셋',text.strip())
            if reset:
                from .state_reset import reset_worker, reset_all
                if reset[1]:return reset_worker(self.worker('account'+reset[1]))
                return chr(10).join(reset_all(self.manager))
            detail=re.fullmatch(r'([123])\s*번(?:\s*계정)?\s*(현황|메뉴)',text.strip())
            if detail:
                from .channel_menu import account_menu
                return account_menu(self.worker('account'+detail[1]))
            if text.strip() in {'도움말','명령어','메뉴','시작','안녕','안녕하세요'}:
                return ('계정 원격제어\n1번 용던 변경 / 2번 거던 변경 / 3번 죽던 변경: 선택판매 후 심연 Hard 30회로 전환\n1번 에너지충전: 크리스탈 90개로 에너지 300개 1회 구매\n'
                        '1번 던전 재시작: 종료된 던전 판매 후 재시작 (전투 중이면 유지)\n'
                        '1번 재로그인: 로그인 만료 창 확인 → 그 계정 선택 → 광고 닫기 → 관리 재개\n'
                        '계정 번호는 1~3번 중 선택\n계정별 관리 메뉴: 상태·최근 확인 시각·번개·크리스탈 확인\n관리 재개 / 관리 일시정지: 게임 전투를 유지하며 자동 관리만 제어\n현황: 전체 계정 상태 조회\n'
                        '편의 메뉴: 화면 확대·충전 내역·전체 관리·대기 취소·보고 간격·설정\n'
                        '명령을 한 번 보내면 바로 접수됩니다. 처리 결과는 아래 결과 조회 버튼에서 확인하세요. 완료·실패 결과는 이 채널의 결과 조회에서 확인하세요.')
            if text.strip().startswith('실행확인'):
                return '실행확인 입력은 필요 없습니다. 예: 1번 에너지충전 / 2번 던전 재시작'
            if text.strip() in {'알림 확인', '알림'}:
                from .reports import pause_text
                statuses=[w.status() for w in self.manager.workers]
                alerts=[pause_text({'name':s['name'],'reason':s.get('reason'),'recognition':{'facts':{'balance':s['balance']}} if s.get('balance') is not None else {}},s['id']) for s in statuses if (s.get('paused') or s.get('crystal_blocked')) and s.get('reason') not in {'user_pause','global_emergency_stop'}]
                with self.manager.store.lock:
                    rows=self.manager.store.db.execute("SELECT data FROM events WHERE account='all' AND json_extract(data,'$.kind')='progress_report' ORDER BY time DESC LIMIT 1").fetchall()
                report=json.loads(rows[0][0]).get('text','') if rows else ''
                return '\n\n'.join(alerts + ([report] if report else [])) or '현재 확인이 필요한 알림이 없습니다. 현황 버튼으로 계정 상태를 확인하세요.'
            if text.strip()=='결과 조회':
                rows=self.db.execute('SELECT account,action,status,detail FROM commands WHERE owner=? ORDER BY expires DESC LIMIT 3',(owner,)).fetchall()
                labels={'queued':'대기 중','running':'요청 처리 중','succeeded':'완료','failed':'실패','uncertain':'결과 확인 필요','cancelled':'취소'}
                from .reports import account_summary
                names={w.id:account_summary(w.status())['name'] for w in self.manager.workers}
                blocks=[]
                for a,action,status,detail in rows:
                    body=detail or ('실행 대기 중입니다.' if status=='queued' else '처리 중입니다.')
                    if status=='running':
                        worker=next((w for w in self.manager.workers if w.id==a),None)
                        if worker:
                            from .reports import account_summary
                            summary=account_summary(worker.status())
                            body=summary['title']+' · '+summary['progress']
                            if summary['note']:body+='\n'+summary['note']
                    blocks.append(f"{names.get(a,a)} · {command_label(action)} · {labels.get(status,status)}\n{body}")
                from .channel_menu import branch
                return branch('최근 요청 결과','\n\n'.join(blocks) or '접수된 명령이 없습니다.',[('결과 새로고침','결과 조회'),('전체 현황','현황'),('메뉴','메뉴')])
            if text.strip()=='현황':
                from .reports import format_report
                return self.manager.channel_report() if hasattr(self.manager,'channel_report') else format_report([w.status() for w in self.manager.workers])
            account,action=parse_command(text)
            worker,created=self.queue_command(owner,account,action)
            if not created:
                from .channel_menu import branch
                if action=='world_boss' and worker.world_boss.daily()['played']>=3 and not worker.world_boss.active:
                    return branch(worker.name+' · 월드보스 완료','오늘 3/3회 완료 · 현재 관리 유지',
                        [('계정 현황',worker.id.removeprefix('account')+'번 현황'),('메뉴','메뉴')])
                return branch(worker.name+' · 기존 요청 확인',command_label(action)+' 요청이 이미 있습니다. 중복 실행하지 않습니다.',
                    [('결과 조회','결과 조회'),('계정 현황',worker.id.removeprefix('account')+'번 현황')])
            if action.startswith('dimension:'):
                from .dimension import REGIONS
                target=action.split(':',1)[1]
                label=('차원던전 관리 중지' if target=='stop' else
                    '현재 작업 정리 후 6개 지역 정보 화면 수집 · 수 분 소요 · 새 전투 없음' if target=='scanall' else
                    ('전체 지역 순환' if target=='all' else REGIONS[target][0]+' 30회')+' · 5단계 · 기존 편성')
            elif action.startswith('tower:'):
                label=('현재 화면의 시탑 '+{'normal':'노말','hard':'하드','both':'노말 → 하드'}[action.rsplit(':',1)[1]]+' 100층까지 이어가기') if action.startswith('tower:continue:') else '시험의탑 '+{'stop':'관리 중지','normal':'노말','hard':'하드','both':'노말 100층 → 하드 100층'}[action.split(':')[1]]+' · 기존 5마리로 10층 단위 자동진행'
            elif action.startswith('dungeon:'):
                from .dungeons import label as dungeon_label
                label=dungeon_label(action.split(':',1)[1])+' · 같은 전투는 유지하고, 다른 전투는 보상 정리 후 전환'
            else:
                label=command_label(action) if action.startswith(('blessing:','world_boss','challenge:','swc:','exploration:','relogin')) else {'dimension_arena':'차원 아레나 · 맨 왼쪽 상대로 날개 0개까지 전투 후 하던 작업 복귀',
                       'arena':'아레나 날개소모 후 진행하던 던전 이어서 진행 (없으면 메인 화면 복귀)','purchase':'번개 300개 구매 · 크리스탈 90개 · 1회만','restart':'현재 던전 재시작 (전투 중이면 그대로 유지)','pause':'현재 전투·보상 정산 후 메인 복귀 · 일시정지','resume':'현재 화면 재확인 후 자동 관리 재개'}[action]
            if worker.account.get('observation_only') and action in ('pause','resume'):
                label='화면 관찰 '+('일시정지' if action=='pause' else '재개')+' · 자동 매칭은 시작하지 않습니다.'
            from .channel_menu import branch
            number=worker.id.removeprefix('account')
            return branch(worker.name+' · 요청 접수',label+'\n아직 실행 완료가 아닙니다. 결과 조회에서 처리 상태를 확인하세요.',
                [('결과 조회','결과 조회'),('계정 현황',f'{number}번 현황'),('메뉴','메뉴')])
    def finish(self,cid,status,detail):
        with self.lock:
            self.db.execute('UPDATE commands SET status=?,detail=? WHERE id=?',(status,detail,cid))
        with self.lock:callback=self.callbacks.pop(cid,None)
        def deliver():
            delivered=False
            if callback and time.monotonic()<callback[1]:
                try:
                    class NoRedirect(urllib.request.HTTPRedirectHandler):
                        def redirect_request(self,*args):return None
                    req=urllib.request.Request(callback[0],json.dumps(skill_response(detail),ensure_ascii=False).encode(),{'Content-Type':'application/json'},method='POST')
                    with urllib.request.build_opener(NoRedirect()).open(req,timeout=10) as response:
                        delivered=json.loads(response.read(8192)).get('status')=='SUCCESS'
                except Exception:
                    logging.getLogger('swmanager').warning('Channel completion delivery failed; result remains available')
            data={'kind':'progress_report','text':'[서머너즈워 원격 명령]\n'+detail}
            eid=self.manager.store.event('remote',data)
            if delivered:self.manager.store.notify_status(eid,'channel_sent')
            else:self.manager.notifier.submit(eid,'remote',data)
        if callback:threading.Thread(target=deliver,daemon=True).start()
        else:deliver()
    def run(self):
        while not self.stop.wait(.5):
            with self.lock:rows=self.db.execute("SELECT id,account,action,expires FROM commands WHERE status='queued'").fetchall()
            for cid,account,action,expires in rows:
                with self.lock:
                    claimed=self.db.execute("UPDATE commands SET status='running' WHERE id=? AND status='queued'",(cid,)).rowcount
                if not claimed:continue
                if expires<time.time():self.finish(cid,'failed','명령 유효 시간이 지나 실행하지 않았습니다');continue
                try:
                    worker=self.worker(account)
                    if action=='pause':
                        worker.start_remote(cid,'pause',self.finish)
                    elif action=='resume':
                        if hasattr(self.manager,'resume_worker'):self.manager.resume_worker(worker)
                        else:worker.resume()
                        detail='화면 관찰을 재개했습니다. 자동 매칭은 시작하지 않습니다.' if worker.account.get('observation_only') else '관리 재개 요청을 적용했습니다. 실제 진행은 계정 현황에서 확인하세요.'
                        self.finish(cid,'succeeded',worker.name+': '+detail)
                    elif action in ('world_arena','world_arena_practice'):
                        # 2026-11-25: local queue entry for the dashboard's World Arena 30-match
                        # start (same admission as the button: world_arena_controls.start_worker).
                        # 2026-12-04: world_arena_practice = 일반전 practice (no wings, not ranked-journaled).
                        from .world_arena_controls import start_worker
                        state,message=start_worker(self.manager,worker,practice=action=='world_arena_practice')
                        self.finish(cid,'succeeded',worker.name+': '+message)
                    elif action.startswith('dungeon:'):
                        worker.start_remote(cid, action, self.finish, channel_repeat=True)
                    elif action=='relogin':
                        from .relogin import start as relogin
                        relogin(self.manager,worker,cid,self.finish)
                    else:worker.start_remote(cid,action,self.finish)
                except Exception as exc:
                    from .windows_input import WindowsInputError
                    if isinstance(exc,WindowsInputError) and str(exc)=='windows_realtime_yield':
                        with self.lock:
                            self.db.execute("UPDATE commands SET status='queued',detail='시간 제한 입력 직후 이어서 처리합니다' WHERE id=? AND status='running'",(cid,))
                        continue
                    self.finish(cid,'failed',str(exc) if isinstance(exc,ValueError) else '원격 명령을 시작하지 못했습니다')
    def start(self):threading.Thread(target=self.run,daemon=True).start()

def compact_image(raw):
    """2026-11-18: report PNGs used up the free ngrok monthly transfer (ERR_NGROK_725).
    Send a JPEG when it is clearly smaller; the PNG on disk is unchanged."""
    try:
        import io
        from PIL import Image
        im=Image.open(io.BytesIO(raw)).convert('RGB')
        out=io.BytesIO();im.save(out,'JPEG',quality=82,optimize=True,progressive=True)
        jpeg=out.getvalue()
        if len(jpeg)<len(raw)*0.8:return jpeg,'.jpg'
    except Exception:
        pass
    return raw,'.png'

class SkillServer:
    def __init__(self,commands,secret,allowed_users,bot_id,port=8791):
        if len(secret)<32 or not allowed_users or not bot_id:raise ValueError('원격 제어 시크릿·허용 사용자·봇 ID 설정이 필요합니다')
        self.commands,self.secret,self.users,self.bot_id,self.port=commands,secret,set(allowed_users),bot_id,port
        self.last_request = None
        self.last_host = None
        self.images = {}
        self.image_lock = threading.RLock()
    def publish_image(self, path, public_url):
        token=secrets.token_urlsafe(32)
        data,suffix=compact_image(Path(path).read_bytes())
        with self.image_lock:
            self.images={k:v for k,v in self.images.items() if v[0]>time.time()}
            self.images[token]=(time.time()+3600,data)
            while len(self.images)>32:self.images.pop(next(iter(self.images)))
        return public_url.rstrip('/')+'/reports/'+token+suffix

    def handle(self,path,body):
        if not hmac.compare_digest(path,'/kakao/skill/'+self.secret):return '인증 실패',403
        try:
            user=body['userRequest']['user']['id']
            if user not in self.users or body['bot']['id']!=self.bot_id:return '허용된 소유자만 사용할 수 있습니다',403
            self.last_request = time.time()
            notification_id=body['userRequest'].get('params',{}).get('notification_id')
            if notification_id:
                if not isinstance(notification_id,str) or not re.fullmatch(r'[a-f0-9]{32}',notification_id):return '알림 식별자 오류',400
                store=self.commands.manager.store
                with store.lock: row=store.db.execute('SELECT account,data FROM events WHERE id=?',(notification_id,)).fetchone()
                if not row:return '알림을 찾을 수 없습니다',404
                data=json.loads(row[1])
                from .reports import pause_text
                return data.get('text') or pause_text(data,row[0]),200
            if body['userRequest'].get('block',{}).get('name')=='웰컴 블록':
                return '계정 관리자에 연결되었습니다.\n아래 버튼으로 현황 확인·던전 재시작을 선택하세요.\n크리스탈은 사용하지 않습니다 · 번개는 자연 회복으로 진행합니다.',200
            callback=body['userRequest'].get('callbackUrl')
            if callback:
                parsed=urllib.parse.urlparse(callback)
                if parsed.scheme!='https' or not (parsed.hostname or '').endswith('.kakao.com') or parsed.port not in {None,443} or parsed.username or parsed.password:
                    raise ValueError('올바른 카카오 콜백 주소가 아닙니다')
                return self.commands.handle(user,body['userRequest']['utterance'],callback),200
            return self.commands.handle(user,body['userRequest']['utterance']),200
        except ValueError as exc:return str(exc),200
        except (KeyError,TypeError):return '올바른 챗봇 요청이 아닙니다',400
    def start(self):
        server=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def reply(self,text,status=200):
                raw=json.dumps(skill_response(text, status==200),ensure_ascii=False).encode()
                self.send_response(status);self.send_header('Content-Type','application/json;charset=utf-8');self.end_headers();self.wfile.write(raw)
            def do_POST(self):
                if not hmac.compare_digest(self.path,'/kakao/skill/'+server.secret):return self.reply('인증 실패',403)
                started=time.perf_counter();utterance=''
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=32768:raise ValueError('요청 크기 오류')
                    body=json.loads(self.rfile.read(size))
                    utterance=str(((body.get('userRequest') or {}).get('utterance') or ''))[:40]
                    # Which public tunnel Kakao is calling (ngrok keeps the public Host).
                    host=(self.headers.get('X-Forwarded-Host') or self.headers.get('Host') or '').split(':')[0].strip().lower()
                    if host and host not in {'127.0.0.1','localhost'}:server.last_host=host
                    text,status=server.handle(self.path,body);self.reply(text,status)
                except ValueError as exc:self.reply(str(exc))
                except (KeyError,TypeError):self.reply('올바른 챗봇 요청이 아닙니다',400)
                finally:
                    # 2026-11-09 user report: replies feel slow. Record where time goes.
                    elapsed=time.perf_counter()-started
                    waited=getattr(server.commands,'last_lock_wait',0.0)
                    log=logging.getLogger('swmanager')
                    (log.warning if elapsed>=1.5 else log.info)(
                        'kakao skill %.2fs (lock wait %.2fs) utterance=%r',elapsed,waited,utterance)
            def do_GET(self):
                if self.path.startswith('/reports/') and self.path.endswith(('.png','.jpg')):
                    token=self.path[len('/reports/'):-4]
                    with server.image_lock: item=server.images.get(token)
                    if not item or item[0]<time.time():
                        self.send_response(404);self.end_headers();return
                    self.send_response(200);self.send_header('Content-Type','image/jpeg' if self.path.endswith('.jpg') else 'image/png')
                    self.send_header('Cache-Control','private, max-age=300');self.send_header('X-Content-Type-Options','nosniff')
                    self.end_headers();self.wfile.write(item[1]);return
                if not hmac.compare_digest(self.path,'/kakao/skill/'+server.secret):
                    self.send_response(404);self.end_headers();return
                raw=b'{"alive": true}'
                self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(raw)
        self.server=ThreadingHTTPServer(('127.0.0.1',self.port),Handler)
        self.commands.start();threading.Thread(target=self.server.serve_forever,daemon=True).start()
    def close(self):self.commands.stop.set();self.server.shutdown();self.server.server_close()
