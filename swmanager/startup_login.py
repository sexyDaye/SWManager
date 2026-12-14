"""Bounded login-only actions, explicitly separate from stopped management."""
import json,logging,subprocess,threading,time
from pathlib import Path
from rta_local.device import MuMuDevice,DeviceError,InputUncertain
from .mumu_launcher import LaunchError

# 2026-12-03 08:30~08:35: 다에·희옥 logins failed four times with a bare 'TimeoutExpired' while the three
# devices and games were loading together (a 5 s screen read / helper command ran over once). One slow read
# discarded the whole login and the account waited 2 min to start over. A failed READ is retried after 2 s
# (input is never retried: InputUncertain still stops); 10 in a row ends the attempt as before.
TRANSIENT_READ=(subprocess.TimeoutExpired,TimeoutError,OSError,DeviceError)
READ_RETRY_LIMIT=10

def transient(exc):
    return isinstance(exc,TRANSIENT_READ) and not isinstance(exc,InputUncertain) and str(exc)!='Stopped'
from .startup import open_store,STORE_OPEN_DELAY

LOGIN_ACTIONS=frozenset({'startup_notice_today','startup_notice_close','startup_start','startup_mail_close',
                        'startup_performance_today','startup_performance_close','startup_download_accept',
                        'startup_update_confirm','startup_store_update','startup_store_play',
                        'startup_player_ad_close','startup_store_promo_later','startup_npc_next'})   # 2026-11-22 forced update; 2026-12-07 MuMu player ad; 2026-12-14 Play Pass offer '나중에'
LOG=logging.getLogger(__name__)
CLOSE_ACTIONS=LOGIN_ACTIONS-{'startup_start','startup_download_accept','startup_update_confirm','startup_store_update','startup_store_play'} | {'login_close_promotion'}

_memo=threading.local()

def screen(w,image):
    # 2026-12-09 speed (design 41): inside one run() read (look) the identity reader and the login route
    # both read the same frame; the second read of that image returns the first result. Outside a look
    # (tests, other callers) nothing is reused.
    active=getattr(_memo,'active',False)
    last=getattr(_memo,'last',None) if active else None
    if last is not None and last[0] is image and last[1] is w:return dict(last[2])
    facts=_screen(w,image)
    if active:_memo.last=(image,w,dict(facts))
    return facts

def _screen(w,image):
    facts=dict(w.rec.startup.facts(image))
    if facts:return facts
    navigation=getattr(w.rec,'navigation',None)
    if navigation:
        facts=dict(navigation.facts(image))
        if facts.get('state')=='dungeon_home':return facts
        # Never collect rewards or dismiss battle results through this route.
        if facts.get('state')=='dungeon_promotion' and facts.get('close_verified') and facts.get('close_xy'):
            if facts.get('overlay') not in {'siege_result','siege_attack_result','rune_inspection'}:
                return {**facts,'startup_action':'login_close_promotion','startup_xy':facts['close_xy']}
    boss_vision=getattr(w.rec,'world_boss',None)
    boss=getattr(w,'world_boss',None)
    activity=getattr(w,'activity',None)
    owned_boss=(getattr(boss,'active',False) or
                getattr(activity,'active',False) and activity.task.get('goal')=='world_boss')
    # A restored Boss job owns its result/shop before the normal worker's first
    # tick enables that detector. This is observation only; restore its switch.
    previous_boss_enabled=boss_vision.enabled if boss_vision is not None else False
    try:
        if boss_vision is not None and owned_boss:boss_vision.enabled=True
        observation=w.rec.recognize(image) if hasattr(w.rec,'recognize') else None
    finally:
        if boss_vision is not None:boss_vision.enabled=previous_boss_enabled
    if observation and (observation.state in {'running','finished','sold','arena_battle','arena_battle_off','arena_victory','arena_rival_result','arena_rival_popup','arena_rival_confirm',
            'arena_preparation','arena_lobby','arena_rivals','arena_match','arena_match_result','tower_battle','tower_result','tower_summary',
            'dimension_running','dimension_finished','exploration_running','shop','charge_method','energy_required',
            'restart','dungeon_restart','sell_select','sell_confirm','sale_warning',
            'dungeon_map','dungeon_world','dungeon_list','dungeon_return'} or observation.state.startswith('wb_')):
        return {'state':observation.state,'existing_game':True}
    # Normal recognition does not own RTA screens. Inspect its visual evidence
    # directly: observe_preflight can rearm a waiting batch and must not run here.
    world=getattr(w,'world_cycle',None)
    if world is not None:
        vision=getattr(world,'preflight_vision',None)
        if vision is None:
            from .world_arena_live import WorldVision
            vision=world.preflight_vision=WorldVision(w.rec.path.parent,w.rec.energy_bank)
        facts=vision.facts(image)
        if facts.get('stage') in {'lobby','support_notice','engraving_warning','spectator_notice'}:
            return {'state':'world_arena_'+facts['stage'],'existing_game':True}
    return {}

def same_screen(a,b,limit=4.0):
    """Two captures show the same still screen (mean absolute grey difference of 160x90 thumbnails)."""
    from PIL import ImageChops,ImageStat
    if a is None or b is None or a.size!=b.size:return False
    x=a.convert('L').resize((160,90));y=b.convert('L').resize((160,90))
    return ImageStat.Stat(ImageChops.difference(x,y)).mean[0]<=limit


def run(w,cfg,allowed,progress,stop,*,transport=None,timeout=900,extra=None,extra_actions=frozenset(),run_id=None,
        input_gap=5.0,changed_gap=None,poll=1.0):
    # 2026-12-09 speed (design 41): input_gap is the wait after a tap while the tapped screen is unchanged
    # (no double tap on a lingering screen); changed_gap (when given) applies once the screen differs from
    # the one that was tapped. poll is the pause between reads. Defaults = unchanged login behaviour.
    # 2026-12-05 카톡 '재로그인'(swmanager/relogin.py): extra(image) reads screens this route does not know
    # (로그인 만료 창, Hive 계정 선택) first; extra_actions are the only extra taps it may return. Default = unchanged.
    def look(image):
        _memo.active=True;_memo.last=None
        try:return (extra(image) if extra else None) or screen(w,image)
        finally:_memo.active=False;_memo.last=None
    device=transport or MuMuDevice(cfg['adb_executable'],w.account['vm_config'],w.account['serial'],threading.Event(),timeout=5)
    device.max_frame_age=cfg.get('mumu',{}).get('frame_max_age_seconds',2)
    device.connect();deadline=time.monotonic()+timeout
    signature=None;stable=0;last_input=float('-inf');attempts={};update_at=None;store_opened=False;input_key=None
    evidence=Path(cfg['data_dir'])/'startup-login-evidence'/w.id/(run_id or getattr(w,'daily_startup',{}).get('run_id') or str(time.time_ns()))
    evidence.mkdir(parents=True,exist_ok=True)
    unknown_since=None;unknown_saved=0;unknown_saved_at=float('-inf')
    read_failures=0
    while time.monotonic()<deadline:
        if not allowed():raise LaunchError('접속 준비 취소 · 새 정지 또는 상태 변경')
        with w.control:
            if not allowed():raise LaunchError('접속 준비 취소 · 새 정지 또는 상태 변경')
            try:
                image=device.capture();facts=look(image)
            except Exception as exc:
                if not transient(exc):raise
                read_failures+=1
                LOG.warning('%s login-only screen read failed (%d/%d): %s',w.id,read_failures,READ_RETRY_LIMIT,
                            type(exc).__name__,exc_info=read_failures==1)
                if read_failures>=READ_RETRY_LIMIT:raise LaunchError('접속 화면 읽기 반복 실패 · '+type(exc).__name__) from exc
                signature=None;stable=0
                if stop.wait(2):raise LaunchError('관리자 종료')
                continue
            read_failures=0
            key=json.dumps(facts,sort_keys=True);stable=stable+1 if key==signature else 1;signature=key
            state=facts.get('state','unknown');action=facts.get('startup_action','')
            if facts.get('state') in ('startup_store_update','startup_store_wait','startup_store_play','startup_store_promo'):update_at=None
            elif not facts and update_at is not None and not store_opened and time.monotonic()-update_at>=STORE_OPEN_DELAY:
                store_opened=True
                try:LOG.info('%s login-only update: Google Play page opened for %s',w.id,open_store(cfg['adb_executable'],w.account['serial']))
                except Exception as exc:LOG.warning('%s login-only update: store page could not be opened: %s',w.id,exc)
            w.last_image=image;w.last_seen=w.last_image_seen=time.time()
            w.state=state;w.frame={'state':state,'facts':{k:v for k,v in facts.items() if k!='state'},'evidence':{'login_only':True}}
            # 2026-12-01: an unregistered popup (12월 출석 이벤트) held all three
            # logins 10 minutes with no log/frame. Record it (observation only).
            if facts:unknown_since=None
            elif unknown_since is None:unknown_since=time.monotonic()
            elif (time.monotonic()-unknown_since>=60 and unknown_saved<5
                    and time.monotonic()-unknown_saved_at>=120):
                unknown_saved+=1;unknown_saved_at=time.monotonic()
                image.save(evidence/f'unrecognized-{unknown_saved}.png')
                LOG.warning('%s login-only screen unrecognized for %ds (frame saved)',w.id,time.monotonic()-unknown_since)
            if (state=='dungeon_home' or facts.get('existing_game')) and stable>=2:
                LOG.info('%s login-only game screen verified (%s); management state preserved',w.id,state)
                image.save(evidence/'ready.png');return
            gap=input_gap if changed_gap is None or key==input_key else changed_gap
            if facts and stable>=2 and action and time.monotonic()-last_input>=gap:
                if action not in LOGIN_ACTIONS and action!='login_close_promotion' and action not in extra_actions:raise LaunchError('허용되지 않은 접속 동작')
                count=attempts.get(action,0)
                # Ads/mail can appear any number of times in one login. Every
                # close still needs two observations and a matching fresh frame.
                if action not in CLOSE_ACTIONS and count>=3:raise LaunchError('접속 화면 전환 확인 필요 · 반복 입력 중단')
                try:
                    fresh=device.capture();current=look(fresh)
                except Exception as exc:
                    # No input without a matching fresh frame; look again next round.
                    if not transient(exc):raise
                    LOG.warning('%s login-only confirm read failed before %s: %s',w.id,action,type(exc).__name__)
                    fresh=current=None
                if current is not None and current==facts and allowed():
                    point=current.get('startup_xy')
                    if not isinstance(point,(list,tuple)) or len(point)!=2:raise LaunchError('접속 버튼 확인 필요')
                    # 2026-12-10 08:58-09:42: every crash relogin of all three accounts died on 'Device frame
                    # expired; no input sent' -- the evidence PNG was written between the confirming capture and the
                    # tap and took the frame past its 2 s age. Tap first, save after; a refused tap (nothing sent) is
                    # looked at again next round instead of ending the whole login.
                    xy=tuple(round(value*fresh.size[i]/(1000,562)[i]) for i,value in enumerate(point))
                    refused=None
                    try:
                        device.tap(xy)
                    except DeviceError as exc:
                        if 'no input sent' not in str(exc):raise
                        refused=exc
                    if refused is not None:
                        # 2026-12-10 14:4x 3번 훈익->희옥: the account-switch reader (OCR) takes longer than the 2 s
                        # frame age on the Android 15 device, so every '다른 계정 로그인' tap was refused. Capture once
                        # more and tap only when that frame shows the same screen as the confirmed one.
                        try:
                            again=device.capture()
                            if same_screen(fresh,again) and allowed():
                                device.tap(xy);refused=None
                        except DeviceError as exc:
                            if 'no input sent' not in str(exc) and not transient(exc):raise
                        except Exception as exc:
                            if not transient(exc):raise
                    if refused is not None:
                        LOG.warning('%s login-only %s not sent (%s); looking again',w.id,action,refused)
                        signature=None;stable=0
                        if stop.wait(1):raise LaunchError('관리자 종료')
                        continue
                    fresh.save(evidence/(action+f'-{count+1}.png'))
                    attempts[action]=count+1;last_input=time.monotonic();stable=0;input_key=key
                    if action=='startup_update_confirm':update_at=time.monotonic();store_opened=False
                    w.history.append((time.time(),action))
                    LOG.info('%s login-only action=%s',w.id,action)
                    progress('game_wait',{'startup_start':'게임 접속 중','startup_mail_close':'우편함 닫는 중',
                              'startup_notice_close':'시작 광고 닫는 중','startup_notice_today':'오늘 광고 숨김 설정 중',
                              'login_close_promotion':'게임 광고 닫는 중','startup_player_ad_close':'플레이어 광고 닫는 중','startup_update_confirm':'게임 업데이트 안내 확인',
                              'startup_store_update':'구글 플레이 업데이트 중','startup_store_play':'업데이트 후 게임 실행',
                              'startup_store_promo_later':'구글 플레이 패스 안내 닫기','startup_npc_next':'새 기능 안내 넘기기'}.get(action,'게임 접속 준비 중'))
        if stop.wait(poll):raise LaunchError('관리자 종료')
    if 'image' in locals():image.save(evidence/'timeout.png')
    raise LaunchError('게임 접속 준비 제한시간 초과')
