"""Manager-owned daily startup: one input owner, independent account readiness."""
import json,logging,os,threading,time,uuid
from datetime import datetime,time as daytime,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from .mumu_launcher import MuMuLauncher,LaunchError

LOG=logging.getLogger(__name__)
KST=ZoneInfo('Asia/Seoul')
PHASES={'scheduled':'예약 대기','vm_starting':'단말 기동 중','android_wait':'Android 부팅 중',
        'game_starting':'서머너즈워 실행 중','game_wait':'게임 접속 확인 중','managed':'자동 관리 중',
        'blocked':'시작 보류','failed':'시작 실패','ready_paused':'접속 완료 · 관리 정지 유지','cancelled':'접속 준비 취소'}

def desktop_ready():
    if os.name!='nt':return True
    import ctypes
    user32=ctypes.WinDLL('user32',use_last_error=True)
    user32.OpenInputDesktop.restype=ctypes.c_void_p
    user32.OpenInputDesktop.argtypes=(ctypes.c_uint32,ctypes.c_bool,ctypes.c_uint32)
    desktop=user32.OpenInputDesktop(0,False,0x0100)
    if not desktop:return False
    user32.CloseDesktop.argtypes=(ctypes.c_void_p,)
    user32.CloseDesktop(desktop)
    return True

def due(settings,now=None):
    now=now or datetime.now(KST)
    local=now.astimezone(KST)
    return bool(settings.get('enabled') and daytime.fromisoformat(settings['start_time'])<=local.time().replace(tzinfo=None)
                <daytime.fromisoformat(settings['catch_up_until']))

def settings_path(cfg):return Path(cfg.get('_config_path',Path(__file__).resolve().parents[1]/'manager-config.json')).parent/'profiles/daily-startup.json'

def load_settings(cfg):
    if not cfg.get('_config_path'):
        return {'enabled':False,'start_time':'08:00:00','catch_up_until':'12:00:00','accounts':[]}
    path=settings_path(cfg)
    if not path.exists():return {'enabled':False,'start_time':'08:00:00','catch_up_until':'12:00:00','accounts':[]}
    s=json.loads(path.read_text(encoding='utf8'))
    if s.get('timezone')!='Asia/Seoul':raise ValueError('자동 시작 시간대 확인 필요')
    if daytime.fromisoformat(s['start_time'])>=daytime.fromisoformat(s['catch_up_until']):raise ValueError('자동 시작 시간 범위 확인 필요')
    ids=s.get('accounts',[])
    if not isinstance(ids,list) or len(ids)!=len(set(ids)) or set(ids)-{a['id'] for a in cfg['accounts']}:raise ValueError('자동 시작 계정 확인 필요')
    for key,lo,hi in [('android_ready_timeout_seconds',10,600),('game_startup_timeout_seconds',30,1800),
                      ('vm_launch_spacing_seconds',0,60),('max_attempts_per_stage',1,3)]:
        if type(s.get(key)) is not int or not lo<=s[key]<=hi:raise ValueError('자동 시작 제한시간 확인 필요')
    return s

class DailyStartup:
    def __init__(self,manager,*,launcher=None):
        self.manager=manager;self.cfg=manager.cfg;self.settings=load_settings(self.cfg)
        if (Path(self.cfg['data_dir'])/'STOP').exists():manager.emergency.set()
        self.stop=threading.Event();self.lock=threading.RLock();self.busy=set();self.manual=set();self.fail_retry={}
        self.launcher=launcher or (MuMuLauncher(self.cfg,self.settings) if self.settings.get('enabled') else None)
        for w in manager.workers:
            w.daily_startup=w.store.flag(w.id,'daily_startup') or {}
            if w.daily_startup.get('phase') in {'managed','ready_paused','game_wait','vm_starting','android_wait','game_starting'}:
                w.daily_startup={**w.daily_startup,'previous_phase':w.daily_startup['phase'],
                                 'phase':'scheduled','detail':'프로그램 재시작 후 단말 확인 대기'}
            w.boot_preparing=False
            w.boot_login_only=False;w.boot_login_cancel=threading.Event()

    def update(self,w,phase,detail='',**extra):
        with self.lock:
            row=dict(getattr(w,'daily_startup',{}))
            row.update(phase=phase,detail=detail,updated=time.time(),**extra)
            if row.get('phase')!=getattr(w,'daily_startup',{}).get('phase'):
                LOG.info('%s daily_startup phase=%s detail=%s',w.id,phase,detail)
            w.daily_startup=row;w.store.flag(w.id,'daily_startup',row)

    def paused_login(self,w):
        # 2026-11-19 08:09: all three accounts were shut down during a challenge
        # (manual_pause=challenge_owned); that reason was missing here, so the
        # boot was 'blocked' and no MuMu started. Login-only preparation never
        # fights, buys or sells; the challenge keeps its ownership afterwards.
        return bool(self.settings.get('prepare_while_paused') is True and
                    w.store.flag(w.id,'manual_pause') in {'global_emergency_stop','windows_emergency_stop','user_pause','challenge_owned'})

    def blocked(self,w,*,for_login=False):
        if not self.settings.get('enabled'):return '자동 시작 꺼짐'
        if self.stop.is_set() or w.stop.is_set():return '관리자 종료'
        login_only=for_login and self.paused_login(w)
        if not login_only and (self.manager.emergency.is_set() or (Path(self.cfg['data_dir'])/'STOP').exists()):return '전체 긴급정지 유지'
        pause=w.store.flag(w.id,'manual_pause')
        if pause and not login_only:return '전체 긴급정지 유지' if pause in {'global_emergency_stop','windows_emergency_stop'} else '사용자 일시정지 유지'
        if w.operation or w.store.unresolved(w.id):return '이전 구매·판매 결과 확인 필요'
        if not desktop_ready():return 'Windows 잠금 해제 대기'
        if w.account.get('observation_only'):return '관찰 전용 계정'
        # 2026-11-30 10:36: the non-login launch path (game already running) asked blocked() without for_login and
        # looped 'blocked (dungeon_change_interrupted)' after the reboot; the recovery set now applies to both paths.
        startup_recovery=bool(self.settings.get('prepare_while_paused') and not pause and
            w.reason in {'unknown_screen_persisted','exploration_screen_unverified','loading_timeout','transition_timeout',
                         # 2026-11-29 12:00 reboot: 다에·희옥 stayed 'blocked' on screen/timeout pauses left from the night
                         # (remote_command_timeout after World Arena stop). Not user decisions, no purchase/sale involved.
                         'remote_command_timeout','activity_unknown_screen','arena_navigation_unverified',
                         'arena_auto_enable_failed','arena_cycle_timeout','world_arena_entry_unacknowledged',
                         'world_arena_entry_screen_required','dimension_arena_unverified',
                         'dungeon_change_interrupted'})   # 11-29: dungeon:death cut off by PC shutdown
        if w.paused.is_set() and not login_only and not startup_recovery and w.reason not in {'adb_disconnected','windows_window_missing'}:return '기존 중단 사유 확인 필요(%s)'%w.reason
        return ''

    def login_guard(self,w):
        marker=Path(self.cfg['data_dir'])/'STOP'
        def snapshot():
            try:stamp=(marker.stat().st_mtime_ns,marker.stat().st_size)
            except FileNotFoundError:stamp=None
            return (w.store.flag(w.id,'manual_pause'),self.manager.emergency.is_set(),
                    getattr(self.manager,'emergency_generation',0),stamp)
        baseline=snapshot();w.boot_login_cancel.clear()
        def allowed():
            desktop=getattr(w.device,'desktop',None)
            if desktop and desktop.emergency_pressed():w.boot_login_cancel.set()
            return not (w.boot_login_cancel.is_set() or self.blocked(w,for_login=True) or snapshot()!=baseline)
        return allowed

    def request(self):
        with self.lock:
            if not self.settings.get('enabled'):return '아침 자동 시작이 비활성화되어 있습니다'
            self.manual.update(self.settings['accounts'])
        return '3계정 시작 준비를 요청했습니다 · 진행 중인 게임과 긴급정지 유지'

    def set_enabled(self,enabled):
        with self.lock:
            self.settings['enabled']=bool(enabled)
            path=settings_path(self.cfg);tmp=path.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(self.settings,ensure_ascii=False,indent=2),encoding='utf8');tmp.replace(path)
            if enabled and self.launcher is None:self.launcher=MuMuLauncher(self.cfg,self.settings)

    def prepare(self,w,today):
        try:
            with w.control:
                login_only=self.settings.get('prepare_while_paused') is True
                reason=self.blocked(w,for_login=login_only)
                if reason:self.update(w,'blocked',reason);return
                # Existing game work belongs to the Worker. Never restart it.
                if not login_only and getattr(w.device,'connected',False) and w.last_image is not None:
                    self.update(w,'game_wait','이미 실행 중인 게임 화면 확인',day=today,game_wait_at=time.time());return
                active_world=getattr(w,'world_cycle',None)
                world_owned=bool(active_world and active_world.active)
                w.boot_preparing=True;w.boot_login_only=login_only
                previous=getattr(w,'daily_startup',{})
                self.update(w,'vm_starting','단말 준비 시작',day=today,run_id=uuid.uuid4().hex,
                            attempt=(int(previous.get('attempt',0)) if previous.get('day')==today else 0)+1,login_only=login_only)
            allowed=self.login_guard(w) if login_only else lambda:not bool(self.blocked(w))
            progress=lambda phase,detail:self.update(w,phase,detail)
            self.launcher.prepare_android(w.account,allowed,progress,self.stop)
            if not allowed():raise LaunchError(self.blocked(w))
            self.launcher.open_game(w.account,allowed,progress)
            if world_owned:
                # 2026-11-23 12:40 account3: a saved World Arena match blocked the whole
                # startup ('기존 실시간 아레나 확인 필요'); MuMu and the game never started.
                # Device + game only; the World Arena cycle reads its own screens.
                self.update(w,'game_wait','게임 실행 · 월드아레나 화면 확인 중',game_wait_at=time.time())
                return
            if login_only and getattr(self.launcher,'last_open_launched',None) is False:
                # 2026-11-19: the game was already in front (manager restart). The
                # login helper waited up to 15 min for a village frame while it
                # held the account (boot_preparing); account1 on an Inferas
                # preparation screen and account2 stayed frozen after every
                # restart. A running game needs no login: its screens belong to
                # the worker (or the challenge) right away.
                pause=w.store.flag(w.id,'manual_pause')
                if pause and pause!='challenge_owned' and self.login_screen(w):
                    # 2026-11-22 account3 (paused): the running game sat on the extra-data
                    # dialog; nobody handled it. A login screen still gets the bounded
                    # login-only route (download/start/ads up to the village).
                    from .startup_login import run as login
                    login(w,self.cfg,allowed,progress,self.stop,timeout=self.settings['game_startup_timeout_seconds'])
                    self.update(w,'ready_paused','메인화면 접속 완료 · 전투·충전 관리 정지 유지',ready_at=time.time())
                    return
                if pause=='challenge_owned':
                    self.update(w,'ready_paused','게임 실행 중 · 챌린지가 화면 관리',ready_at=time.time())
                elif pause:
                    self.update(w,'ready_paused','게임 실행 중 · 관리 정지 유지',ready_at=time.time())
                else:
                    self.update(w,'game_wait','게임 실행 중 · 기존 관리 계속',game_wait_at=time.time())
                return
            if login_only:
                from .startup_login import run as login
                login(w,self.cfg,allowed,progress,self.stop,timeout=self.settings['game_startup_timeout_seconds'])
                # User 2026-12-04 "게임키잖아? 그럼 우편함 … 탐색 … 던전30회 … 월드보스 … 아레나": every game
                # login of this helper starts the game-start order once (no longer only before 12:00).
                if self.settings.get('morning_routine'):
                    from .morning_routine import arm
                    arm(w,datetime.now(KST).date().isoformat(),w.daily_startup['run_id'])
                if w.store.flag(w.id,'manual_pause'):
                    self.update(w,'ready_paused','메인화면 접속 완료 · 전투·충전 관리 정지 유지',ready_at=time.time())
                    return
            with w.control:
                if not allowed():raise LaunchError(self.blocked(w))
                w.device.connected=False
                if w.paused.is_set() and w.reason in {'adb_disconnected','windows_window_missing','unknown_screen_persisted',
                                                     'exploration_screen_unverified','loading_timeout','transition_timeout',
                                                     'remote_command_timeout','activity_unknown_screen','arena_navigation_unverified',
                                                     'arena_auto_enable_failed','arena_cycle_timeout','world_arena_entry_unacknowledged',
                                                     'world_arena_entry_screen_required','dimension_arena_unverified',
                                                     'dungeon_change_interrupted'}:
                    w.resume()
                self.update(w,'game_wait','게임 화면을 읽고 접속하는 중',game_wait_at=time.time())
        except Exception as exc:
            reason=self.blocked(w,for_login=bool(getattr(w,'boot_login_only',False)))
            text=reason or (str(exc) if isinstance(exc,LaunchError) else '단말 준비 오류 · '+type(exc).__name__)
            cancelled=bool(getattr(w,'boot_login_only',False) and 'allowed' in locals() and not allowed())
            if cancelled:text='새 정지 또는 상태 변경으로 접속 준비 중단'
            self.update(w,'cancelled' if cancelled else 'blocked' if reason else 'failed',text)
            self.fail_retry[w.id]=time.monotonic()+120
            # 2026-12-03: four bare 'TimeoutExpired' failures left no call site; keep the traceback.
            LOG.warning('%s daily startup deferred: %s',w.id,text,exc_info=not isinstance(exc,LaunchError))
        finally:
            w.boot_preparing=False;w.boot_login_only=False
            with self.lock:self.busy.discard(w.id)

    def login_screen(self,w,device=None):
        """One fresh frame of a running game: is it a login/update screen?"""
        try:
            if device is None:
                import threading as _t
                from rta_local.device import MuMuDevice
                device=MuMuDevice(self.cfg['adb_executable'],w.account['vm_config'],w.account['serial'],_t.Event(),timeout=5)
                device.connect()
            return bool(w.rec.startup.facts(device.capture()))
        except Exception as exc:
            LOG.warning('%s login screen check failed: %s',w.id,exc)
            return False

    def refresh(self,w):
        row=getattr(w,'daily_startup',{})
        if row.get('phase')=='ready_paused':
            # 2026-11-19: login-only readiness ends once the pause is released
            # (challenge finished, explicit resume). A verified stable screen then
            # reads as normal management; nothing else changes here.
            if not (w.store.flag(w.id,'manual_pause') or w.paused.is_set()) and self.screen_managed(w):
                self.update(w,'managed','게임 화면 확인 · 자동 관리 중 (크리스탈 사용 안 함)',managed_at=time.time())
            return
        if row.get('phase')!='game_wait':return
        reason=self.blocked(w)
        if reason:self.update(w,'blocked',reason);return
        if time.time()-row.get('game_wait_at',row.get('updated',time.time()))>self.settings['game_startup_timeout_seconds']:
            self.update(w,'failed','게임 접속 제한시간 초과');return
        if self.screen_managed(w):
            self.update(w,'managed','게임 화면 확인 · 기존 관리 시작',managed_at=time.time())

    def screen_managed(self,w):
        # A current verified observation, not process existence, establishes readiness.
        frame=w.frame or {};state=w.state
        safe=(state in {'dungeon_home','running','finished','sold','restart','dungeon_restart',
                        'dungeon_map','dungeon_world','dungeon_list','dungeon_return',
                        'arena_lobby','arena_rivals','arena_battle','arena_victory','arena_match',
                        'dimension_running','dimension_finished','tower_map','tower_battle','tower_summary',
                        'exploration_running','exploration_menu','world_arena_lobby'}
              or state.startswith('wb_')
              or state.startswith('world_arena_') and state not in {'world_arena_preparing','world_arena_waiting'})
        return bool(safe and w.last_image is not None and time.time()-getattr(w,'last_image_seen',0)<10
                and frame.get('state')==state and state not in {'unknown','waiting','loading','startup_loading'}
                and not state.startswith('startup_') and state!='dungeon_promotion'
                and not w.paused.is_set() and w.streak>=self.cfg.get('stable_frames',2))

    def scan(self,now=None):
        now=now or datetime.now(KST);today=now.astimezone(KST).date().isoformat()
        for w in self.manager.workers:
            if w.id not in self.settings.get('accounts',[]):continue
            with self.lock:
                if w.id in self.busy:continue
                manual=w.id in self.manual
                if manual:self.manual.discard(w.id)
            self.refresh(w)
            if not manual and not due(self.settings,now):continue
            row=getattr(w,'daily_startup',{})
            if row.get('day')==today and row.get('phase') in {'managed','game_wait','ready_paused','cancelled'} and not manual:continue
            if not manual and (time.monotonic()<self.fail_retry.get(w.id,0) or
                    row.get('day')==today and row.get('phase')=='failed' and row.get('attempt',0)>=self.settings['max_attempts_per_stage']):continue
            reason=self.blocked(w,for_login=True)
            if reason:
                if row.get('phase')!='blocked' or row.get('detail')!=reason or row.get('day')!=today:
                    self.update(w,'blocked',reason,day=today,attempt=0)
                continue
            with self.lock:self.busy.add(w.id)
            threading.Thread(target=self.prepare,args=(w,today),daemon=True,name='morning-'+w.id).start()

    REPLAY_ORPHAN_SECONDS=60

    def release_replay_orphans(self,now=None):
        """2026-12-03: a replay-study pause whose run process is gone (PC shutdown, app update) is released.
        Only the study's own pause (swmanager.replay_study.orphan_pause); never during a login, a user's pause stays."""
        now=time.monotonic() if now is None else now
        if now<getattr(self,'_next_orphan_check',0):return
        self._next_orphan_check=now+self.REPLAY_ORPHAN_SECONDS
        from . import replay_study
        for w in self.manager.workers:
            with self.lock:
                if w.id in self.busy:continue
            if w.store.flag(w.id,'manual_pause')!='user_pause' or getattr(w,'boot_preparing',False):continue
            try:
                st=replay_study.orphan_pause(w.id)
                if not st:continue
                replay_study.mark_orphan_stopped(w.id,st)
                LOG.warning('%s replay study run gone (state %s, last update %s); releasing its pause',w.id,st.get('state'),st.get('updated'))
                if hasattr(self.manager,'resume_worker'):self.manager.resume_worker(w)
                else:w.resume()
                if getattr(w,'daily_startup',{}).get('phase')=='ready_paused':
                    self.update(w,'game_wait','리플레이 수집 정지 해제 · 관리 재개',game_wait_at=time.time())
            except Exception:
                LOG.exception('%s replay study orphan check failed',w.id)

    def start(self):
        if not self.cfg.get('_config_path') or not settings_path(self.cfg).exists():return
        def loop():
            while not self.stop.is_set():
                try:self.scan()
                except Exception:LOG.exception('daily startup scheduler failed')
                try:self.release_replay_orphans()
                except Exception:LOG.exception('replay orphan check failed')
                self.stop.wait(2)
        with self.lock:
            if getattr(self,'thread',None) is not None and self.thread.is_alive():return
            # Direct GUI launches must prepare the devices too, at any hour.
            # A one-shot request bypasses only the morning schedule and cached
            # success; prepare() retains account, transaction and stop guards.
            if self.settings.get('enabled'):
                self.request()
                LOG.info('Manager launch requested startup preparation for %s',','.join(self.settings['accounts']))
            self.thread=threading.Thread(target=loop,daemon=True,name='daily-startup');self.thread.start()

    def summary(self):
        if not self.settings.get('enabled'):return '아침 자동 시작 꺼짐'
        rows=[]
        for w in self.manager.workers:
            if w.id in self.settings['accounts']:
                row=getattr(w,'daily_startup',{})
                rows.append((w.account.get('summoner_name') or w.name)+' · '+(row.get('detail') or '예약 대기'))
        return '매일 오전 08:00 · Windows 로그인 후 실행\n'+'\n'.join(rows)
