"""Manager/Kakao ownership for the independent, continuous challenge engine."""
import json,logging,threading,time
from contextlib import contextmanager
from pathlib import Path

LOG=logging.getLogger('swmanager')

class Stopped(RuntimeError):pass

class ManagedOwner:
    def __init__(self,service):self.service=service
    def check(self):
        s=self.service;w=s.w
        if s.abort.is_set() or w.stop.is_set():raise Stopped('관리자 종료')
        if w.device.desktop.emergency_pressed():
            (Path(w.cfg['data_dir'])/'STOP').write_text('F8 emergency stop\n',encoding='utf8');w.emergency.set()
        if w.emergency.is_set() or (Path(w.cfg['data_dir'])/'STOP').exists():raise Stopped('긴급정지')
        if w.store.flag(w.id,'manual_pause')!='challenge_owned':raise Stopped('사용자 정지 또는 입력 소유권 변경')
        if w.operation or w.store.unresolved(w.id):raise Stopped('미정산 거래')
    def allow_queue(self):return not self.service.task.get('stop_requested') and not (Path(self.service.w.cfg['data_dir'])/'RESTART_HOLD').exists()
    @contextmanager
    def transaction(self):
        with self.service.w.control:
            self.check();yield

class ChallengeService:
    def __init__(self,worker):
        self.w=worker;self.task=worker.store.flag(worker.id,'challenge_task') or {}
        self.abort=threading.Event();self.thread=None;self.next_request=None;self.manager=None;self.saved_at=0
    MODES=('challenge','swc')
    LABELS={'challenge':'챌린지','swc':'SWC 스페셜배틀'}
    @property
    def mode(self):return self.task.get('mode','challenge') if isinstance(self.task,dict) else 'challenge'
    def state_path(self,mode=None):
        # 2026-11-20: SWC Special Battle keeps separate records and evidence.
        mode=mode or self.mode
        return Path(self.w.cfg['data_dir'])/('challenge' if mode=='challenge' else mode)/('managed-'+self.w.id+'.json')
    @property
    def path(self):
        return self.__dict__.get('_path') or self.state_path()
    @path.setter
    def path(self,value):self.__dict__['_path']=value
    @property
    def active(self):return bool(self.task.get('enabled'))
    def save(self):self.w.store.flag(self.w.id,'challenge_task',self.task);self.saved_at=time.monotonic()
    def summary(self,mode=None):
        out=dict(self.task) if mode in (None,self.mode) else {'enabled':False,'mode':mode}
        try:
            from rta_challenge.session import read_json_with_retry
            data=read_json_with_retry(self.state_path(mode) if mode else self.path,attempts=3);rows=data['matches']
            out.update(played=len(rows),wins=sum(r['result']=='victory' for r in rows),losses=sum(r['result']=='defeat' for r in rows),
                       match_active=bool(data.get('current')),continuous=True)
            if (mode or self.mode)=='swc':
                from rta_challenge.session import day
                today=[r for r in rows if r.get('day')==day()]
                out.update(mode='swc',today_played=len(today),today_wins=sum(r['result']=='victory' for r in today),
                           today_losses=sum(r['result']=='defeat' for r in today))
        except (OSError,ValueError,KeyError):pass
        return out
    def request(self,cid=None,callback=None,mode='challenge'):
        w=self.w
        if mode not in self.MODES:raise ValueError('알 수 없는 모드입니다.')
        if self.active and self.thread and self.thread.is_alive() and self.mode!=mode:
            # Challenge <-> SWC: finish the current match, leave, then start the other.
            self.defer(cid,mode+':start',callback);return
        if w.emergency.is_set() or w.stop.is_set() or (Path(w.cfg['data_dir'])/'STOP').exists():raise ValueError('긴급정지 해제 후 챌린지를 요청해 주세요.')
        if w.cfg.get('input_backend')!='mumu_direct':raise ValueError('챌린지는 MuMu 직접 제어에서 실행할 수 있습니다.')
        if w.operation or w.store.unresolved(w.id):raise ValueError('미정산 구매·판매를 먼저 확인해 주세요.')
        if self.next_request and self.next_request[2]:self.next_request[2](self.next_request[0],'cancelled','챌린지 계속 요청으로 후속 작업 취소')
        self.next_request=None;self.task.pop('next_request',None);self.task.pop('next_action',None)
        if self.active and self.thread and self.thread.is_alive():
            self.task.pop('stop_requested',None);self.save()
            if callback:callback(cid,'succeeded',w.name+(': SWC 스페셜배틀 계속 진행 · 중복 시작 없음' if self.mode=='swc' else ': 챌린지 계속 진행 · 중복 시작 없음'))
            return
        self.task.update(enabled=True,phase='entry',continuous=True,mode=mode);self.task.pop('stop_requested',None);self.save()
        world=getattr(w,'world_cycle',None)
        if world is not None and (getattr(world,'active',False) or (getattr(world,'task',None) or {}).get('start_requested')):
            # 2026-11-18: a ranked World Arena batch is stopped first (no new
            # queue). With a match or input still in flight it stays active and
            # the normal activity switch enters the challenge after that match;
            # otherwise the lobby check below takes over at once.
            world.stop_validation()
            if getattr(world,'active',False):
                w.start_remote(cid or ('challenge-'+w.id),'challenge_entry',callback or (lambda *args:None));return
        # Reuse verified home/battle settlement without creating a ranked queue.
        from rta_challenge.runtime import ChallengeVision
        image=w.device.observe()
        root=Path(w.cfg['_config_path']).resolve().parent
        world=getattr(w,'world_cycle',None)
        vision=getattr(getattr(world,'adapter',None),'vision',None)
        normal_lobby=bool(vision and all(vision.hit(image.convert('RGB').resize((1000,562)),n) for n in ('lobby_title','ranking','challenge')))
        challenge_vision=ChallengeVision(root)
        if (challenge_vision.lobby(image) or challenge_vision.run_end(image) or normal_lobby
                or self.mode_screen(image,mode)):self.activate(cid,callback)
        elif w.state in {'running','dimension_running'} and not w.operation:
            # 2026-11-19: like ranked World Arena, a running repeat battle (or
            # Inferas) keeps going in the background; the entry route only hides
            # its window. It used to be stopped and sold first (account3).
            if w.state=='dimension_running':
                from rta_local.entry import background_dimension
                background_dimension(w)
            self.activate(cid,callback)
        elif w.store.flag(w.id,'manual_pause')=='challenge_owned':self.activate(cid,callback)
        else:w.start_remote(cid or ('challenge-'+w.id),'challenge_entry',callback or (lambda *args:None))
    def mode_screen(self,image,mode=None):
        """2026-11-20 17:07: the SWC lobby is unknown to the normal recognizer; a
        challenge-entry return home then waited 180 s. The mode's own lobby or
        its World Arena entry button means the runner can take over at once."""
        mode=mode or self.mode
        if mode=='challenge':return False
        try:
            from rta_challenge.runtime import MODES
            root=Path(self.w.cfg['_config_path']).resolve().parent
            vision=MODES[mode]['vision'](root)
            return bool(vision.lobby(image) or vision.entry_button(image.convert('RGB').resize((1000,562)),None))
        except Exception:
            LOG.exception('%s %s screen check failed',self.w.id,mode);return False
    def activate(self,cid=None,callback=None,*,restoring=False):
        w=self.w
        with w.control:
            # 2026-11-21 07:30: a deferred 'swc:start' is dispatched from the finishing
            # challenge thread itself (run() finally). That thread is still alive, so
            # this check silently dropped the SWC start on all 3 accounts. The current
            # (finishing) thread never counts as a running challenge.
            if self.thread and self.thread.is_alive() and self.thread is not threading.current_thread():return
            if w.emergency.is_set() or w.stop.is_set() or w.operation or w.store.unresolved(w.id):raise ValueError('정지·미정산 상태에서는 챌린지를 시작하지 않습니다.')
            w.pause('user_pause');w.store.flag(w.id,'manual_pause','challenge_owned');w.reason='challenge_owned'
            self.task.update(enabled=True,phase='starting',continuous=True)
            if not restoring:self.task.pop('stop_requested',None)
            self.save()
            self.abort.clear();self.thread=threading.Thread(target=self.run,daemon=True,name='challenge-'+w.id);self.thread.start()
        if callback:callback(cid,'succeeded',w.name+(': SWC 스페셜배틀 시작 · 오늘 20판까지 진행 후 일반 관리' if self.mode=='swc' else ': 챌린지 연속 진행 시작 · 중지/다른 작업 요청까지 계속'))
    def restore(self):
        next_request=self.task.get('next_request')
        if next_request and self.manager:
            commands=getattr(getattr(self.manager,'skill_server',None),'commands',None)
            self.next_request=(next_request['id'],next_request['action'],commands.finish if commands else None,next_request.get('channel_repeat',False))
        if self.active and self.w.store.flag(self.w.id,'manual_pause')=='challenge_owned':self.activate(restoring=True)
        elif self.w.store.flag(self.w.id,'manual_pause')=='challenge_owned':
            # Ownership left by a stopped/superseded challenge: leave it cleanly.
            self.release_stale()
        elif not self.active and self.leftover_screen():
            # 2026-11-19: challenge result/run-end/lobby still on screen without a
            # running challenge (crash, early exit): close it the same way.
            self.release_stale()
    def leftover_screen(self):
        w=self.w
        if w.emergency.is_set() or w.stop.is_set() or w.store.flag(w.id,'manual_pause'):return False
        try:
            from rta_challenge.runtime import ChallengeVision
            image=w.device.observe()
            v=ChallengeVision(Path(w.cfg['_config_path']).resolve().parent)
            return bool(v.run_end(image) or v.result(image) or v.lobby(image))
        except Exception:
            return False
    def stop(self,cid=None,callback=None):
        if self.next_request and self.next_request[2]:self.next_request[2](self.next_request[0],'cancelled','챌린지 중지 요청으로 후속 작업 취소')
        self.next_request=None;self.task.pop('next_request',None);self.task.pop('next_action',None)
        self.task['stop_requested']=True;self.save()
        if not self.thread or not self.thread.is_alive():
            self.task.update(enabled=False,phase='stopped');self.save()
            if self.w.store.flag(self.w.id,'manual_pause')=='challenge_owned' and not self.w.emergency.is_set():
                # Leftover ownership: close challenge screens, then normal management.
                try:self.release_stale()
                except Exception:
                    LOG.exception('%s challenge stop cleanup failed',self.w.id);self.w.pause('user_pause')
            activity=getattr(self.w,'activity',None)
            if activity and activity.active and activity.task.get('goal')=='challenge_entry':
                if activity.callback:activity.callback(activity.task['id'],'cancelled',self.w.name+': 챌린지 입장 취소')
                activity.task.update(goal='pause',id='challenge-stop-'+self.w.id)
                activity.callback=lambda *args:None;activity.save()
        if callback:callback(cid,'succeeded',self.w.name+': 현재 챌린지 경기 종료 후 중지 · 새 매칭 없음')
    def release_stale(self,cid=None,action='resume',callback=None,channel_repeat=False):
        """2026-11-19 14:42: the challenge thread had already stopped for review,
        a new request only marked it 'superseded' and challenge_owned stayed, so
        the account refused every Kakao request ('계정이 일시정지 중'). Run the
        challenge once more in exit mode (settle/close leftover screens, leave
        the lobby, no new queue); its normal end dispatches the request. If the
        exit fails, ownership is released and the request still runs."""
        w=self.w
        self.next_request=(cid,action,callback,channel_repeat)
        self.task.update(enabled=True,stop_requested=True,phase='exiting',next_action=action,
                         next_request={'id':cid,'action':action,'channel_repeat':channel_repeat})
        self.save()
        LOG.info('%s challenge ownership left over -> exit run, then %s',w.id,action)
        try:self.activate(restoring=True)
        except ValueError as exc:
            self.next_request=None;self.task.update(enabled=False,phase='stopped');self.save()
            self.release_owner();raise
        return True
    ATTENTION_RETRY_SECONDS=60
    ATTENTION_RETRY_WINDOW=1800
    ATTENTION_RETRY_LIMIT=3
    def schedule_retry(self):
        """2026-11-20 account3 12:59 (unread run-end overlay) and account2 12:22
        (ADB capture timeout): an error stop left the account owned by the
        challenge and idle until a restart or a new request. Retry the same way
        a manager restart restores it, at most 3 times in 30 minutes; after that
        run the exit path once (close leftover screens) and hand the account
        back to normal management. User pause, emergency stop and manager exit
        never retry (they are Stopped, or checked again before acting)."""
        w=self.w;now=time.time()
        self.retries=[t for t in getattr(self,'retries',[]) if now-t<self.ATTENTION_RETRY_WINDOW]
        give_up=len(self.retries)>=self.ATTENTION_RETRY_LIMIT
        if not give_up:self.retries.append(now)
        def later():
            if self.abort.wait(self.ATTENTION_RETRY_SECONDS):return
            if w.stop.is_set() or w.emergency.is_set() or (Path(w.cfg['data_dir'])/'STOP').exists():return
            if (Path(w.cfg['data_dir'])/'RESTART_HOLD').exists():return
            if (self.thread and self.thread.is_alive()) or self.task.get('phase')!='attention':return
            if w.store.flag(w.id,'manual_pause')!='challenge_owned':return
            try:
                if give_up:
                    LOG.warning('%s challenge stopped %d times in 30 min -> leave it and resume normal management',w.id,self.ATTENTION_RETRY_LIMIT)
                    self.release_stale()
                else:
                    LOG.warning('%s challenge stopped for review -> automatic retry %d/%d',w.id,len(self.retries),self.ATTENTION_RETRY_LIMIT)
                    self.activate(restoring=True)
            except Exception:
                LOG.exception('%s challenge automatic retry failed',w.id)
        threading.Thread(target=later,daemon=True,name='challenge-retry-'+w.id).start()
    def notify_exhausted(self):
        w=self.w
        reason='swc_exhausted' if self.mode=='swc' else 'challenge_exhausted'
        data={'kind':'management_pause','name':w.name,'reason':reason,'paused':False,'state':'dungeon_home'}
        try:
            eid=w.store.event(w.id,data);w.notifier.submit(eid,w.id,data)
        except Exception:LOG.exception('%s challenge exhausted notice failed',w.id)
        LOG.info('%s challenge: today\'s attempts used up -> normal management',w.id)
    def release_owner(self):
        w=self.w
        if w.store.flag(w.id,'manual_pause')=='challenge_owned':
            w.store.flag(w.id,'manual_pause',False)
            if not w.emergency.is_set():w.resume()
    def defer(self,cid,action,callback,*,channel_repeat=False):
        w=self.w
        if not self.active:
            if w.store.flag(w.id,'manual_pause')=='challenge_owned' and not (self.thread and self.thread.is_alive()):
                return self.release_stale(cid,action,callback,channel_repeat)
            return False
        if not self.thread or not self.thread.is_alive():
            if w.store.flag(w.id,'manual_pause')=='challenge_owned':
                return self.release_stale(cid,action,callback,channel_repeat)
            self.task.update(enabled=False,phase='superseded');self.save();return False
        if self.next_request and self.next_request[2]:self.next_request[2](self.next_request[0],'cancelled','더 최근 요청으로 전환')
        self.next_request=(cid,action,callback,channel_repeat)
        self.task.update(stop_requested=True,next_action=action,next_request={'id':cid,'action':action,'channel_repeat':channel_repeat});self.save()
        # 2026-11-22 16:08 account2: a Challenge request during SWC waited for the current
        # match with no trace; the user saw "no response". Record when it was taken.
        LOG.info('%s %s request %s received during %s -> starts after the current match',w.id,action,cid,self.mode)
        return True
    def frame(self,image,f,data):
        w=self.w
        w.last_image=image;w.last_seen=w.last_image_seen=time.time();w.state='challenge_'+f['stage']
        w.frame={'state':w.state,'facts':f,'evidence':{'challenge':True}}
        phase='waiting_reset' if f['stage']=='challenge_exhausted' else f['stage']
        changed=phase!=self.task.get('phase');self.task.update(phase=phase,updated=time.time())
        if 'lives' in f:self.task['lives']=f['lives']
        if changed or time.monotonic()-self.saved_at>3:self.save()
    DEVICE_WAIT_SECONDS=1800
    DEVICE_RETRY_SECONDS=15
    def connect_runner(self,Runner,root,LobbyEntry):
        """2026-11-19 08:09: a restore right after PC boot met no MuMu and stopped
        for review; nothing restarted it once MuMu was up. A missing device is a
        wait: the morning startup boots MuMu and logs in first (boot_preparing),
        then the runner connects. Ownership/stop checks still end the wait."""
        from rta_local.device import DeviceError
        w=self.w;deadline=time.monotonic()+self.DEVICE_WAIT_SECONDS;logged=False
        while True:
            if getattr(w,'boot_preparing',False):
                error=None
            else:
                try:return Runner(root,w.id,None,self.path,None,owner=ManagedOwner(self),on_frame=self.frame,entry=LobbyEntry(w),
                                  renderer=getattr(getattr(w,'device',None),'renderer',None),mode=self.mode)
                except DeviceError as exc:error=exc
            if self.abort.is_set() or w.stop.is_set():raise Stopped('관리자 종료')
            if w.store.flag(w.id,'manual_pause')!='challenge_owned':raise Stopped('사용자 정지 또는 입력 소유권 변경')
            if time.monotonic()>deadline:raise error or RuntimeError('MuMu 단말 준비 대기 시간 초과')
            if not logged:
                LOG.info('%s challenge waits for MuMu/game startup before connecting',w.id);logged=True
            self.task.update(phase='device_wait',updated=time.time());self.task.pop('halt_reason',None);self.save()
            self.abort.wait(self.DEVICE_RETRY_SECONDS)
    def run(self):
        w=self.w;root=Path(w.cfg['_config_path']).resolve().parent;normal_end=False;exhausted=False;failed=False
        try:
            from rta_challenge.runtime import Runner
            from rta_local.entry import LobbyEntry
            runner=self.connect_runner(Runner,root,LobbyEntry)
            try:runner.run(None);normal_end=True
            finally:getattr(runner,'close',lambda:None)()
            exhausted=getattr(runner,'exhausted',False) is True
        except Stopped as exc:
            self.task.update(phase='attention',halt_reason=str(exc))
        except Exception as exc:
            self.task.update(phase='attention',halt_reason=str(exc));LOG.exception('%s challenge stopped for review',w.id);failed=True
        finally:
            if w.stop.is_set() or self.abort.is_set() or ((Path(w.cfg['data_dir'])/'RESTART_HOLD').exists() and not self.task.get('stop_requested')):
                self.task['phase']='suspended';self.save();return
            with w.control:
                deferred=self.next_request;self.next_request=None
                if normal_end and exhausted:
                    self.task.update(enabled=False,phase='exhausted',exhausted_at=time.time());self.task.pop('next_action',None);self.task.pop('next_request',None)
                    self.save();self.release_owner();self.notify_exhausted()
                elif normal_end:
                    self.task.update(enabled=False,phase='stopped');self.task.pop('next_action',None);self.task.pop('next_request',None)
                    if w.store.flag(w.id,'manual_pause')=='challenge_owned' and not deferred:
                        # 2026-11-20 사용자: '전체 중지' left every account paused on the
                        # World Arena entry screen. A challenge stop hands the account
                        # back to normal management (main screen, dungeons, arena).
                        self.save();self.release_owner()
                        LOG.info('%s challenge stopped -> normal management resumes',w.id)
                elif w.store.flag(w.id,'manual_pause')!='challenge_owned' or w.emergency.is_set():
                    self.task.update(enabled=False,phase='paused')
                self.save()
                if failed and not deferred and self.task.get('phase')=='attention' and not w.emergency.is_set():
                    self.schedule_retry()
                if not normal_end and deferred and self.task.get('phase')=='attention':
                    # 2026-11-19: the user asked for other work; do not keep the
                    # account owned by a challenge that stopped on the way out.
                    cid,action,callback,repeat=deferred
                    self.task.update(enabled=False);self.save();self.release_owner()
                    LOG.warning('%s challenge exit failed; ownership released for %s',w.id,action)
                    try:
                        if action!='resume':w.start_remote(cid,action,callback,channel_repeat=repeat)
                        elif callback:callback(cid,'succeeded',w.name+': 관리 재개')
                    except Exception as exc:
                        if callback:callback(cid,'failed',w.name+': '+(str(exc) if isinstance(exc,ValueError) else '후속 요청을 시작하지 못했습니다'))
                    deferred=None
                if not normal_end and deferred and deferred[2]:deferred[2](deferred[0],'failed',w.name+': 챌린지 입력 확인 필요 · 후속 요청 미실행')
                if normal_end and deferred and not w.emergency.is_set():
                    cid,action,callback,repeat=deferred
                    LOG.info('%s %s finished -> starting the waiting request %s (%s)',w.id,self.mode,action,cid)
                    w.store.flag(w.id,'manual_pause',False);w.resume()
                    try:
                        if action!='resume':w.start_remote(cid,action,callback,channel_repeat=repeat)
                        elif callback:callback(cid,'succeeded',w.name+': 관리 재개')
                    except Exception as exc:
                        # 2026-11-18: a refused follow-up used to end this thread with
                        # an exception and the request never got an answer.
                        LOG.warning('%s challenge follow-up %s refused: %s',w.id,action,exc)
                        if callback:callback(cid,'failed',w.name+': '+(str(exc) if isinstance(exc,ValueError) else '후속 요청을 시작하지 못했습니다'))

def menu(worker):
    from .channel_menu import branch
    n=worker.id.removeprefix('account');s=worker.challenge.summary()
    text=f"{s.get('played',0)}판 · {s.get('wins',0)}승 {s.get('losses',0)}패\n중지나 다른 작업 요청까지 계속 진행\n3패 종료 안내 후 라이프 초기화 확인 · 도전 소진 시 다음 초기화 대기"
    return branch((worker.account.get('summoner_name') or worker.name)+' · 챌린지',text,
        [('연속 시작/계속',n+'번 챌린지 시작'),('현재 판 후 중지',n+'번 챌린지 중지'),('새로고침',n+'번 챌린지 현황'),('뒤로',n+'번 현황')])


SWC_DAILY=20

def swc_records(worker):
    """2026-11-20 SWC Special Battle records, kept apart from challenge/ranked:
    today's played/wins/losses (20 a day) and the event total."""
    from rta_challenge.session import day,read_json_with_retry
    out={'today':day(),'played':0,'wins':0,'losses':0,'draws':0,'total':0,'total_wins':0,'total_losses':0}
    try:rows=read_json_with_retry(worker.challenge.state_path('swc'),attempts=3)['matches']
    except (OSError,ValueError,KeyError):rows=[]
    for r in rows:
        out['total']+=1;out['total_wins']+=r['result']=='victory';out['total_losses']+=r['result']=='defeat'
        if r.get('day')==out['today']:
            out['played']+=1;out['wins']+=r['result']=='victory';out['losses']+=r['result']=='defeat';out['draws']+=r['result']=='draw'
    task=worker.challenge.task if worker.challenge.mode=='swc' else {}
    out.update(active=bool(task.get('enabled')),phase=task.get('phase'),remaining=max(0,SWC_DAILY-out['played']))
    return out

def swc_line(worker):
    r=swc_records(worker);name=worker.account.get('summoner_name') or worker.name
    state='진행 중' if r['active'] else '대기'
    return f"{name} · 오늘 {r['played']}/{SWC_DAILY}판 {r['wins']}승 {r['losses']}패 · 누적 {r['total']}판 {r['total_wins']}승 {r['total_losses']}패 · {state}"

def swc_menu(worker):
    from .channel_menu import branch
    n=worker.id.removeprefix('account')
    return branch((worker.account.get('summoner_name') or worker.name)+' · SWC 스페셜배틀',swc_line(worker)+'\n하루 20판 · 소진 시 일반 관리 복귀',
        [('시작',n+'번 SWC 시작'),('현재 판 후 중지',n+'번 SWC 중지'),('새로고침',n+'번 SWC 현황'),('뒤로',n+'번 현황')])


def swc_names():
    try:
        root=Path(__file__).resolve().parents[1]
        return json.loads((root/'profiles/templates/swc/pool.json').read_text(encoding='utf8'))['names']
    except (OSError,ValueError,KeyError):return {}

def swc_stats(workers):
    """SWC-only statistics over every account's SWC records (never challenge):
    our picks/wins per monster, opponents faced and our wins against them, bans."""
    from rta_challenge.session import read_json_with_retry
    own={};opp={};ours={};theirs={};matches=0;wins=0
    for w in workers:
        try:rows=read_json_with_retry(w.challenge.state_path('swc'),attempts=3)['matches']
        except (OSError,ValueError,KeyError):continue
        for r in rows:
            if r.get('result') not in ('victory','defeat','draw'):continue
            matches+=1;won=r['result']=='victory';wins+=won;d=r.get('draft') or {}
            for m in d.get('remaining') or d.get('own') or []:
                c=own.setdefault(m,[0,0]);c[0]+=1;c[1]+=won
            for m in d.get('opponent') or []:
                c=opp.setdefault(m,[0,0]);c[0]+=1;c[1]+=won
            if d.get('our_ban'):ours[d['our_ban']]=ours.get(d['our_ban'],0)+1
            if d.get('their_ban'):theirs[d['their_ban']]=theirs.get(d['their_ban'],0)+1
    return {'matches':matches,'wins':wins,'own':own,'opponent':opp,'our_bans':ours,'their_bans':theirs}

def swc_stats_text(workers,limit=6):
    s=swc_stats(workers);names=swc_names();n=lambda m:names.get(m,m)
    if not s['matches']:return 'SWC 통계: 아직 기록된 경기 없음'
    rate=lambda c:f"{c[0]}판 {round(100*c[1]/c[0])}%"
    top=lambda d:sorted(d.items(),key=lambda kv:(-kv[1][0],kv[0]))[:limit]
    lines=[f"SWC 통계 · 전체 {s['matches']}판 {s['wins']}승 ({round(100*s['wins']/s['matches'])}%)"]
    if s['own']:lines.append('우리 출전: '+', '.join(f"{n(m)} {rate(c)}" for m,c in top(s['own'])))
    if s['opponent']:lines.append('상대 픽(우리 승률): '+', '.join(f"{n(m)} {rate(c)}" for m,c in top(s['opponent'])))
    if s['our_bans']:lines.append('우리 밴: '+', '.join(f"{n(m)} {k}" for m,k in sorted(s['our_bans'].items(),key=lambda kv:-kv[1])[:limit]))
    if s['their_bans']:lines.append('상대 밴: '+', '.join(f"{n(m)} {k}" for m,k in sorted(s['their_bans'].items(),key=lambda kv:-kv[1])[:limit]))
    return '\n'.join(lines)
