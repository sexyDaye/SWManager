import json
import hashlib
import logging
import math
import re
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from .vision import Observation, action_coordinates
from .adb import ADBConnectionError
from .reports import REASONS
from .dungeons import preparation_verified, ABYSS_DUNGEONS, SUPPORTED_DUNGEONS, home_dungeon
from .windows_input import WindowsInputError
from contextlib import nullcontext

LOG = logging.getLogger('swmanager')


def validate_config(config):
    from .reports import interval_minutes
    interval_minutes(config.get('report_interval_minutes', 15))
    offset = config.get('tap_offset_pixels', 0)
    if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= 2:
        raise ValueError('tap_offset_pixels must be an integer from 0 to 2')
    active = [a for a in config.get('accounts', []) if a.get('enabled', False)]
    if any(a.get('activity_mode') not in (None,'normal','world_arena_only') for a in active):
        raise ValueError('activity_mode must be normal or world_arena_only')
    if 'world_arena_account' in config or 'world_arena_validation_accounts' in config:
        from .world_arena_config import validate_permissions
        validate_permissions(config,{a['id'] for a in active})
    if not 1 <= len(active) <= 3:
        raise ValueError('Enable between one and three accounts')
    backend = config.get('input_backend', 'adb')  # legacy test fixtures only
    minimum=config.get('recharge_min_crystals',2000 if backend=='mumu_direct' else 90)
    if type(minimum) is not int or minimum<(2000 if backend=='mumu_direct' else 90):
        raise ValueError('Invalid minimum crystal balance for recharge')
    if backend not in {'windows', 'adb','mumu_direct'}:
        raise ValueError('Unsupported input backend')
    for field in (('id',) if backend == 'windows' else ('id', 'serial')):
        values = [a.get(field) for a in active]
        if any(not isinstance(v, str) or not v.strip() for v in values) or len(set(values)) != len(values):
            raise ValueError(f'Active accounts need unique nonempty {field}')
    if backend == 'windows':
        from .windows_input import Window, viewport
        bindings = []
        for a in active:
            binding = a.get('window', {})
            if not binding.get('process_name') or not binding.get('title_regex'):
                raise ValueError('Windows 계정별 창 연결이 필요합니다')
            re.compile(binding['title_regex'])
            viewport(Window(1, 1, '', '', (0, 0, 1920, 1120)), binding)
            bindings.append((binding['process_name'].lower(), binding['title_regex']))
            if config.get('mode') == 'live' and binding.get('viewport_verified') is not True:
                raise ValueError('LIVE 실행 전 계정별 Windows 캡처·좌표 검수가 필요합니다')
        if len(set(bindings)) != len(bindings):
            raise ValueError('계정마다 다른 Windows 창 연결이 필요합니다')
        options = config.get('windows', {})
        for key in ('mouse_idle_seconds', 'frame_max_age_seconds', 'focus_timeout_seconds'):
            v = options.get(key, 2)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
                raise ValueError('Invalid Windows timing: ' + key)
        minimum = options.get('minimum_viewport', [630, 354])
        if not isinstance(minimum, list) or len(minimum) != 2 or any(
                isinstance(v, bool) or not isinstance(v, int) or v < 32 for v in minimum):
            raise ValueError('Invalid Windows minimum viewport')
    if any(not re.fullmatch(r'[A-Za-z0-9_-]+', a['id']) for a in active):
        raise ValueError('Account IDs must use letters, numbers, underscore or hyphen')
    if config.get('mode') not in {'observe', 'dry_run', 'live'}:
        raise ValueError('mode must be observe, dry_run or live')
    for key in ('poll_seconds', 'loading_grace', 'unknown_grace', 'transition_timeout'):
        if not isinstance(config.get(key), (int, float)) or config[key] <= 0:
            raise ValueError(f'{key} must be positive')
    speed = config.get('active_poll_seconds', min(.15, config['poll_seconds']))
    if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not math.isfinite(speed) or not 0 < speed <= config['poll_seconds']:
        raise ValueError('active_poll_seconds must be positive and no greater than poll_seconds')
    if not isinstance(config.get('stable_frames'), int) or config['stable_frames'] < 2:
        raise ValueError('stable_frames must be at least two')
    for a in active:
        if a.get('recharge', {}).get('enabled'):
            c = a['recharge']
            if c.get('period') not in {'daily', 'session'}:
                raise ValueError('Recharge period: daily or session')
            ZoneInfo(c.get('timezone', 'Asia/Seoul'))
            for key in ('max_count', 'max_crystals'):
                if c.get(key) is None and c.get('automatic_policy') == 'below_100':
                    continue
                if not isinstance(c.get(key), int) or isinstance(c[key], bool) or c[key] < 0:
                    raise ValueError(f'Recharge {key} must be a nonnegative integer')
    return active


class Worker:
    REPEAT_CLOSE_GRACE = 3.0  # seconds a closed repeat window may still be on screen
    REPEAT_RUNNING_HOLD = 900.0  # 2026-12-18: no idle dungeon entry this long after a repeat battle was seen running
    SALE_DONT_SHOW_WAIT = 2.0  # seconds a ticked '오늘 하루 다시보지 않기' may take to show

    def __init__(self, account, config, adb, recognizer, store, notifier, emergency, session):
        self.account, self.cfg, self.device, self.rec = account, config, adb, recognizer
        self.adb = self.device  # compatibility for offline regression fixtures
        self.store, self.notifier, self.emergency, self.session = store, notifier, emergency, session
        self.id, self.name = account['id'], account.get('name', account['id'])
        self.battle_continue_gate=store.flag(self.id,'battle_continue_input') or {}
        self.paused = threading.Event()
        self.control = threading.RLock()
        self.stop = threading.Event()
        self.state, self.reason, self.last_action = 'waiting', '', ''
        self.pause_event_id = None
        self.numeric_wait_since = None
        self.promotion_since=None
        self.promotion_attempts=[]
        self.user_wait_reason, self.user_wait_clock = '', None
        self.expected, self.deadline = None, 0
        self.operation, self.baseline = None, None
        self.last_image = None
        self.last_image_seen = None
        self.last_signature, self.streak = None, 0
        self.unrecognized_since, self.loading_since = None, None
        self.planned_signature = None
        self.frame = None
        self.last_energy = None
        self.energy_seen = None
        self.ameria_saved = self.store.flag(self.id, 'ameria_snapshot') or {}
        self.ameria_snapshot = self.ameria_saved
        self.ameria_display_saved = self.store.flag(self.id, 'ameria_display_snapshot') or {}
        self.ameria_display = self.ameria_display_saved
        self.crystal_saved = self.store.flag(self.id, 'crystal_snapshot') or {}
        self.crystal_snapshot = self.crystal_saved
        self.ameria_standard_dungeon_day = self.store.flag(self.id, 'ameria_standard_dungeon_day')
        self.logged_signature = None
        self.progress = {'count': None, 'total': None, 'updated': None}
        self.progress_candidate = None
        self.battle_frame_signature = None
        self.battle_frame_changed_at = None
        self.frame_stalled = False
        self.navigation_attempt = None
        self.recovering_sale = False
        self.history = deque(maxlen=60)
        self.restarts = 0
        self.last_seen = None
        if account.get('observation_only'):
            cache=Path(config['data_dir'])/'screen-cache'/self.id
            try:
                from PIL import Image
                meta=json.loads(cache.with_suffix('.json').read_text(encoding='utf8'))
                if meta.get('account')==self.id and meta.get('visibility_revision')==2 and 0<meta['captured_at']<=time.time():
                    self.last_image=Image.open(cache.with_suffix('.png')).convert('RGB')
                    self.last_image_seen=meta['captured_at']
            except (OSError,ValueError,KeyError,TypeError):pass
        self.observed_activity={}
        self.observation_error=''
        self.recovery_signature, self.recovery_streak = None, 0
        self.next_recovery_check = 0
        self.last_recovery_check = None
        self.remote_ticket = None
        self.channel_repeat_batch = self.store.flag(self.id,'channel_repeat_batch') or {}
        self.channel_charge_route = False
        self.initial_entry_failed_until=0
        self.world_cycle=None
        if hasattr(self.rec,'path'):
            from .world_arena_live import WorldCycle
            self.world_cycle=WorldCycle(self)
            # 2026-12-09 design 36: a game account without its own World Arena profile has no engine to install.
            if config.get('input_backend')=='mumu_direct' and self.world_cycle.runtime is not None:
                from rta_local.runner import install_local_policy
                install_local_policy(self.world_cycle)
        from .arena import ArenaCycle
        self.arena_cycle=ArenaCycle(self)
        from .tower import TowerCycle
        self.tower_cycle=TowerCycle(self)
        from .activity import ActivityTransition
        self.activity=ActivityTransition(self)
        from .dimension import DimensionCycle
        self.dimension_cycle=DimensionCycle(self)
        from .exploration import ExplorationCycle
        self.exploration_cycle=ExplorationCycle(self)
        from .dimension_arena import DimensionArenaCycle
        self.dimension_arena=DimensionArenaCycle(self)
        if hasattr(self.rec,'exploration'):
            self.rec.exploration.raid_target=self.account.get('exploration',{}).get('target')=='chaos5'
        from .daily_missions import DailyMissionCycle
        self.daily_cycle=DailyMissionCycle(self)
        from .mailbox import MailboxCycle   # 2026-11-21 mailbox energy + heart energy purchase
        self.mailbox_cycle=MailboxCycle(self)
        from .village_tasks import VillageTaskCycle   # 2026-12-16 design 44: shop purchases + full buildings
        self.village_cycle=VillageTaskCycle(self)
        from .world_boss import WorldBossCycle
        self.world_boss=WorldBossCycle(self)
        from .challenge import ChallengeService
        self.challenge=ChallengeService(self)
        if self.store.flag(self.id,'dungeon_change_pending'):
            self.paused.set()
            self.reason='dungeon_change_interrupted'
        self.recharge_confirmed = False
        self.purchase_confirmation_at = None
        self.sale_confirmation_at = None
        blocked=self.store.flag(self.id,'crystal_blocked')
        if blocked is None:
            with self.store.lock:
                prior=self.store.db.execute("SELECT data FROM events WHERE account=? AND json_extract(data,'$.kind')='management_pause' ORDER BY time DESC LIMIT 1",(self.id,)).fetchone()
            blocked=bool(prior and json.loads(prior[0]).get('reason')=='Insufficient crystals')
            if blocked:self.store.flag(self.id,'crystal_blocked',True)
        self.crystal_blocked = bool(blocked)
        from . import crystal_policy
        if not crystal_policy.allowed(config):
            # User 2026-11-18: crystals are never spent. Keep the existing
            # no-recharge route (energy hold) on for every account.
            if not self.crystal_blocked:self.store.flag(self.id,'crystal_blocked',True)
            self.crystal_blocked=True
        self.balance_probe_active=False
        self.balance_probe_due=self.crystal_blocked and crystal_policy.allowed(config)
        self.next_balance_probe=float(self.store.flag(self.id,'next_balance_probe') or 0)
        self.run_dir = Path(config['data_dir']) / 'screens' / uuid.uuid4().hex
        self.run_dir.mkdir(parents=True)
        manual_pause=self.store.flag(self.id,'manual_pause')
        unresolved = self.store.unresolved(self.id)
        if unresolved and not manual_pause:
            if all(row[1] == 'sale' for row in unresolved) and not self.store.flag(self.id,'dungeon_change_pending'):
                self.paused.set()
                self.resume()
            else:
                self.pause('unresolved_operation_after_restart')
                self.next_recovery_check = 0
        if manual_pause:
            self.paused.set();self.reason=manual_pause
        elif (not self.paused.is_set() and not unresolved and not self.activity.active
                and self.activity.task.get('goal') == 'ameria_complete'
                and not (self.store.flag(self.id,'blessing_mode') or {}).get('enabled')
                and self.ameria_saved.get('count') == 0):
            from .world_arena_live import day
            if self.account.get('ameria_run_day') == day():
                self.paused.set()
                self.reason = 'ameria_complete'

    def period(self):
        c = self.account.get('recharge', {})
        if c.get('period') == 'daily':
            return datetime.now(ZoneInfo(c.get('timezone', 'Asia/Seoul'))).date().isoformat()
        # Session budget deliberately survives program restarts until user changes session_id.
        return self.session

    def save_diagnostic(self, name):
        """Save the last frame under this run's folder; returns the path or None. Never raises.
        2026-12-04 12:20 옥절: storage maintenance (11:26) removed the still-empty run folder and a diagnostic save
        raised FileNotFoundError -> worker_error pause. The folder is recreated on demand."""
        if self.last_image is None:
            return None
        path = self.run_dir / name
        try:
            self.run_dir.mkdir(parents=True, exist_ok=True)
            self.last_image.save(path)
            return path
        except Exception:
            LOG.warning('%s: diagnostic save failed %s', self.id, name)
            return None

    def pause(self, reason):
        with self.control:
            if getattr(self,'arena_cycle',None) and self.arena_cycle.request:
                self.arena_cycle.finish_request('failed','관리 중단 · '+REASONS.get(reason,reason))
            if (getattr(self,'arena_cycle',None) and getattr(self.arena_cycle,'deferred',None)
                    and reason in {'user_pause','global_emergency_stop','windows_emergency_stop'}):
                self.arena_cycle.cancel_deferred('관리 중단 · '+REASONS.get(reason,reason))
            if reason in {'user_pause','global_emergency_stop','windows_emergency_stop'}:
                challenge=getattr(self,'challenge',None)
                if challenge and challenge.active:
                    challenge.task.update(enabled=False,phase='paused');challenge.save()
                self.store.flag(self.id,'manual_pause',reason)
                self.reason=reason
            if self.paused.is_set():
                return
            self.paused.set()
            self.next_recovery_check = time.monotonic() + self.cfg.get('recovery_check_seconds', 60)
            self.reason = reason
            self.history.append((time.time(), '정지: ' + reason))
            screenshot = None
            if self.last_image is not None:
                path = self.save_diagnostic(f'{uuid.uuid4().hex}.png')
                if path:
                    screenshot = str(path)
                else:
                    LOG.error('%s: screenshot save failed', self.id)
            data = {'kind': 'management_pause', 'name': self.name, 'reason': reason, 'state': self.state,
                    'last_action': self.last_action, 'paused': True,
                    'screenshot': screenshot, 'operation_id': self.operation,
                    'time': datetime.now(ZoneInfo('Asia/Seoul')).isoformat(), 'recognition': self.frame}
            try:
                if self.operation:
                    self.store.finish(self.operation, 'uncertain')
                eid = self.store.event(self.id, data)
                self.pause_event_id = eid
                self.notifier.submit(eid, self.id, data)
            except Exception:
                self.emergency.set()
                LOG.error('Recording failed: global input blocked')
            LOG.warning('%s paused: %s', self.id, reason)
            if self.remote_ticket:
                self.finish_remote('uncertain' if self.operation else 'failed', self.name + ': ' + (REASONS.get(reason, reason)))

    def finish_remote(self, status, detail):
        ticket,self.remote_ticket=self.remote_ticket,None
        if ticket and ticket['action'].startswith('dungeon:') and status=='succeeded':
            self.store.flag(self.id,'dungeon_change_pending',False)
            if ticket.get('channel_repeat'):
                self.set_channel_repeat_batch(ticket['id'],ticket['action'].split(':',1)[1])
                self.arena_cycle.schedule_probe(time.monotonic())
                self.store.flag(self.id,'arena_probe_after_service',False)
            if ticket['id'].startswith('arena-return-'):
                self.store.flag(self.id,'arena_return_dragon',False)
        if ticket:ticket['callback'](ticket['id'],status,detail)

    USER_DUNGEON_PRIORITY_SECONDS=3*3600

    def note_user_dungeon_choice(self,action):
        """User 2026-11-11: an explicit dungeon choice wins over red energy for that batch."""
        if action.startswith('dungeon:'):
            self.store.flag(self.id,'user_dungeon_priority',{'target':action.split(':',1)[1],
                            'until':time.time()+self.USER_DUNGEON_PRIORITY_SECONDS})

    def start_remote(self, command_id, action, callback, *, channel_repeat=False):
        if (str(action).startswith('blessing:') and action!='blessing:off'
                and not self.crystal_spending_allowed()):
            # 2026-11-18: refuse before a running challenge/World Arena is
            # stopped for a request that crystals-off can never start.
            raise ValueError('크리스탈 사용 안 함 설정이라 아메리아 축복(충전) 모드는 시작하지 않습니다.')
        challenge=getattr(self,'challenge',None)
        if challenge:
            if action=='challenge:start':return challenge.request(command_id,callback)
            if action=='swc:start':return challenge.request(command_id,callback,mode='swc')
            if action=='swc:stop':return challenge.stop(command_id,callback)
            if action=='challenge:stop':return challenge.stop(command_id,callback)
            if action!='challenge_entry' and challenge.defer(command_id,action,callback,channel_repeat=channel_repeat):return
        from . import blessing_mode
        if action.startswith('blessing:'):
            with self.control:blessing_mode.start(self,action.split(':',1)[1],command_id,callback)
            return
        if str(action).startswith('dungeon:'):self.note_user_dungeon_choice(action)
        with self.control:
            activity_options = {'channel_repeat': True} if channel_repeat else {}
            if self.account.get('activity_mode')=='world_arena_only':
                if action=='pause':
                    if self.world_cycle:self.world_cycle.stop_validation()
                    self.pause('user_pause')
                    callback(command_id,'succeeded',self.name+': 월드아레나 일시정지');return
                raise ValueError('월드아레나 전용 모드입니다. 일반 전투·구매·판매 요청은 실행하지 않습니다.')
            if self.account.get('observation_only'):
                if action=='pause':
                    if self.world_cycle and self.world_cycle.active:
                        detail=self.world_cycle.stop_validation()
                    else:
                        self.pause('user_pause');detail='화면 관찰을 일시정지했습니다. 게임에는 입력하지 않았습니다.'
                    callback(command_id,'succeeded',self.name+': '+detail);return
                raise ValueError('이 계정은 관찰 전용입니다. 현황·화면 조회는 가능하며, 일반 전투·구매·판매는 실행하지 않습니다.')
            if self.cfg['mode']!='live' or self.emergency.is_set():raise ValueError('LIVE 모드가 아니거나 긴급정지 중입니다')
            if action=='world_boss' and not self.world_boss.active and self.world_boss.available_info():
                # 2026-11-19: the game announced World Boss is settling until a time.
                from .world_boss import unavailable_text
                callback(command_id,'cancelled',self.name+': '+unavailable_text(self.world_boss.available_info())+' · 남은 횟수 유지');return
            if action=='world_boss' and not self.world_boss.active and self.world_boss.daily()['played']>=3:
                callback(command_id,'succeeded',self.name+': 월드보스 오늘 3/3회 완료 · 현재 관리 유지');return
            if action=='world_boss' and (self.operation or self.store.unresolved(self.id)):
                raise ValueError('미확인 구매·판매를 먼저 확인해 주세요.')
            if action=='world_boss:stop' or (action=='pause' and self.world_boss.active):
                self.world_boss.stop(command_id,callback,pause=action=='pause');return
            darena=getattr(self,'dimension_arena',None)
            if action=='pause' and darena is not None and darena.active:
                # 2026-12-12 17:59 칸다소바 (user "아까 멈추랄때 안멈추고 지금왜저래"): pause during Dimension Arena became a
                # 'go home then pause' activity that waited for every wing (10 more minutes of fights), then counted
                # the battle transitions as unknown and stopped as activity_unknown_screen. Pause means stop now.
                # 18:23 (user "재개 눌렀는데 재개를 못하네"): ending the request there also switched its screen vision off,
                # so the resume met an unknown VICTORY screen. Keep the request as 'no more wings' (stop_for_activity):
                # paused now; after a resume it closes the result, leaves the lobby and ends 'cancelled' at the village.
                darena.return_for_activity()
                self.pause('user_pause')
                callback(command_id,'succeeded',self.name+': 차원 아레나 중지 · 일시정지(진행 중인 판은 게임 자동전투로 끝남 · 재개하면 결과창 정리 후 마을 복귀)');return
            if action=='exploration:start':
                # 2026-11-28 user: "전체 8시간 탐색전투 시작 … 크리스탈 제한없이 1회에 한해 … 다른 아레나나 월드보스
                # 차원아레나 월드아레나 중 요청을 날릴수도있으니". The request is stored per account (one IV
                # purchase granted) and runs at the next idle village: Arena drains, World Boss and Dimension
                # Arena finish first; a World Arena batch stops after its current match, the exploration starts,
                # then the same batch continues (as for World Boss). Challenge requests were deferred above.
                result=self.exploration_cycle.request(command_id,callback,source='owner')
                world=self.world_cycle;wt=(getattr(world,'task',None) or {}) if world else {}
                if (result=='queued' and world and not wt.get('no_more_matches')
                        and (world.active or wt.get('start_requested') or str(self.state).startswith('world_arena_'))):
                    batch=wt.get('batch_request') or {}
                    self.store.flag(self.id,'exploration_return_world',{'batch_id':batch.get('id'),'day':wt.get('day')})
                    world.stop_validation()
                    self.activity.request('exploration-home-'+str(command_id),'home',lambda *args:None)
                    LOG.info('%s exploration request during World Arena: current match settles, then village',self.id)
                return
            # 2026-11-18: 'dimension_arena' joins the goals that end a ranked
            # World Arena run after its current match (it used to wait for the
            # whole wing batch because World Arena ticks first).
            normal_goal=(action in {'arena','dimension_arena','pause','world_boss','challenge_entry'} or action.startswith(('dungeon:','tower:','dimension:')))
            if normal_goal and self.world_cycle and (self.world_cycle.active or self.state.startswith(('world_arena_','challenge_'))
                    or getattr(self.world_cycle,'task',{}).get('start_requested')):
                if action=='world_boss' and self.world_cycle.active and not self.world_cycle.task.get('no_more_matches'):
                    batch=self.world_cycle.task.get('batch_request') or {}
                    self.store.flag(self.id,'world_boss_return_world',{'batch_id':batch.get('id'),'day':self.world_cycle.task.get('day')})
                self.world_cycle.stop_validation()
                self.activity.request(command_id,action,callback,**activity_options);return
            if action=='challenge_entry':
                self.activity.request(command_id,action,callback);return
            if action=='world_boss':
                if self.world_boss.active:raise ValueError('월드보스 요청이 이미 진행 중입니다.')
                self.rec.world_boss.enabled=True
                observation=self.rec.recognize(self.device.capture())
                if observation.state.startswith('wb_'):
                    self.world_boss.start(command_id,callback)
                else:self.activity.request(command_id,action,callback)
                return
            if self.world_boss.active:
                raise ValueError('월드보스 진행 중입니다. 월드보스 중지 후 다른 전투를 선택해 주세요.')
            if action.startswith('dimension:'):
                from .dimension import normalize
                target=action.split(':',1)[1]
                if target=='stop':
                    ticket,self.dimension_cycle.request=self.dimension_cycle.request,None
                    if ticket:ticket[1](ticket[0],'cancelled',self.name+': 사용자가 차원 정보 수집을 중지했습니다.')
                    self.dimension_cycle.task['enabled']=False;self.dimension_cycle.task['phase']='stopped';self.dimension_cycle.save()
                    self.pause('user_pause');callback(command_id,'succeeded',self.name+': 차원 자동 관리 중지 · 전투는 유지');return
                inspect_only=target=='scanall'
                target=normalize('all' if inspect_only else target)
                image=self.device.observe() if hasattr(self.device,'observe') else self.device.capture()
                observation=self.rec.recognize(image)
                if not observation.state.startswith('dimension_') and observation.state!='dungeon_world':
                    self.activity.request(command_id,action,callback);return
                if inspect_only and self.dimension_cycle.active and not self.dimension_cycle.task.get('inflight') and observation.state in {'dimension_regions','dimension_list','dimension_drops','dimension_drop_sets','dimension_drop_stage_options'}:
                    from .dimension import REGIONS
                    current=observation.facts.get('region') or self.dimension_cycle.current();task=self.dimension_cycle.task
                    task.update(inspect_only=True,regions=[current]+[k for k in REGIONS if k!=current],index=0,loop=False)
                    if observation.state=='dimension_list':
                        task.pop('drop_probe',None);task.pop('drops_done_for_entry',None)
                    self.dimension_cycle.save();self.resume(allow_dungeon=True)
                    self.dimension_cycle.track_scan(command_id,callback);return
                self.dimension_cycle.start(target)
                self.dimension_cycle.task['inspect_only']=inspect_only;self.dimension_cycle.save()
                if observation.state.startswith('dimension_') and observation.facts.get('region') in self.dimension_cycle.task['regions']:
                    task=self.dimension_cycle.task;regions=task['regions'];index=regions.index(observation.facts['region'])
                    task['regions']=regions[index:]+regions[:index]
                    if observation.state=='dimension_running':task.update(phase='running',inflight=True)
                    self.dimension_cycle.save()
                self.store.flag(self.id,'dungeon_change_pending',False)
                self.resume(allow_dungeon=True)
                if inspect_only:self.dimension_cycle.track_scan(command_id,callback)
                else:callback(command_id,'succeeded',self.name+': 차원 전투 모드를 적용했습니다. 실제 진행 횟수는 계정 현황에서 확인하세요.')
                return
            if action=='dimension_arena':
                if self.dimension_cycle.exiting:raise ValueError('차원 전투 보상 정산이 끝난 뒤 요청해 주세요.')
                if self.tower_cycle.active:raise ValueError('시험의탑 진행 중입니다. 시험의탑 중지 후 요청해 주세요.')
                if self.arena_cycle.phase or self.arena_cycle.request:raise ValueError('아레나 날개 소모가 끝난 뒤 요청해 주세요.')
                # Keep an active Inferas batch intact; the arena cycle folds its
                # window and verifies the same batch again on return.
                self.dimension_arena.request(command_id,callback);return
            if self.dimension_cycle.active and not action.startswith('tower:'):
                if action=='pause':
                    self.pause('user_pause');callback(command_id,'succeeded',self.name+': 차원 자동 관리 일시정지 · 전투는 유지');return
                if action=='arena' and not self.dimension_cycle.exiting:
                    # User 2026-11-13: the Arena button was refused during Inferas.
                    # The batch keeps running in the background (like a repeat
                    # battle); the window is folded, wings are spent, then the
                    # Inferas window is reopened.
                    self.arena_cycle.start_request(command_id,callback,defer=True);return
                if not action.startswith('dungeon:'):
                    raise ValueError('차원 모드 중입니다. 차원 중지 후 다른 전투를 선택해 주세요.')
                # User 2026-11-10: choosing a dungeon ends the Inferas batch. The
                # dungeon change stops the running batch; the dimension exit then
                # sells its rewards and hands the world map to the change.
                self.dimension_cycle.task.update(enabled=False,phase='background_for_world_arena',
                                                 user_stopped=True,inflight=False)
                self.dimension_cycle.save()
            if action in {'tower:continue:normal','tower:continue:hard','tower:continue:both'}:
                self.tower_cycle.follow_current(command_id,action.rsplit(':',1)[1],callback);return
            if action in {'tower:normal','tower:hard','tower:both'} and not self.state.startswith('arena_'):
                self.tower_cycle.follow_current(command_id,action.split(':',1)[1],callback);return
            if action in {'pause','tower:stop'}:
                self.activity.request(command_id,'pause',callback);return
            if (action.startswith(('tower:','dungeon:')) or action=='arena') and (self.tower_cycle.active or self.arena_cycle.phase or self.state.startswith(('tower_','arena_')) or (self.remote_ticket and self.remote_ticket['action'].startswith('dungeon:'))):
                self.activity.request(command_id,action,callback,**activity_options);return
            if action.startswith('tower:'):
                if action=='tower:stop':
                    self.tower_cycle.cancel();callback(command_id,'succeeded',self.name+': 시험의탑 관리 중지');return
                self.tower_cycle.start(command_id,action.split(':',1)[1],callback);return
            if self.tower_cycle.active:raise ValueError('시험의탑 진행 중입니다. 시험의탑 관리 중지 후 다른 작업을 요청해 주세요.')
            if action=='arena':
                if (self.store.flag(self.id,'dungeon_change_pending') and not self.remote_ticket
                        and not self.store.flag(self.id,'manual_pause')):
                    self.activity.request(command_id,action,callback);return
                self.arena_cycle.start_request(command_id,callback,defer=True);return
            if self.arena_cycle.request or self.arena_cycle.phase:
                raise ValueError('날개 확인·소모 및 던전 복귀가 끝난 후 요청해 주세요.')
            if not self.remote_ticket and self.store.unresolved(self.id):self.retire_stale_sale_on_request()
            if self.remote_ticket or self.store.unresolved(self.id):raise ValueError('처리 중이거나 결과가 불확실한 작업을 먼저 확인해 주세요')
            changing=action.startswith('dungeon:')
            if changing:
                from .dungeons import normalize
                normalize(action.split(':',1)[1])
                if action=='dungeon:raid':
                    for name in ('raid_open','raid_difficulty','raid_choose_five','raid_enter','raid_repeat_30','raid_start'):
                        action_coordinates(self.rec.profile,name,self.rec.profile['size'])
                self.rec.validate_live(self.account.get('sale_conditions_confirmed'),False)
                for name in ('stop_battle','confirm_stop_battle','select_dungeon','open_cairos',
                             'choose_giant','choose_dragon','choose_death','choose_hard','set_repeat_30'):
                    action_coordinates(self.rec.profile,name,self.rec.profile['size'])
                if not getattr(self.rec,'navigation',None) or not self.rec.navigation.specs:
                    raise ValueError('던전 변경 화면 등록이 필요합니다')
            if action not in {'purchase','restart'} and not changing:raise ValueError('지원하지 않는 원격 명령')
            if action=='purchase':
                if not self.crystal_spending_allowed():
                    raise ValueError('크리스탈 사용 안 함 설정이라 번개 충전 요청은 실행하지 않습니다. 번개는 자연 회복 후 50 이상이면 던전이 자동 재개됩니다.')
                self.rec.validate_live(self.account.get('sale_conditions_confirmed'),True)
                action_coordinates(self.rec.profile,'open_remote_charge',self.rec.profile['size'])
            if changing and hasattr(self.rec,'dimension'):self.rec.dimension.enabled=True   # an Inferas window must be named, not read as an untitled battle
            image=(self.device.observe() if hasattr(self.device, 'observe') else self.device.capture());o=self.rec.recognize(image)
            allowed={'running','finished','sold','restart'}
            if (action in {'purchase','restart'} and o.state=='dungeon_home'
                    and getattr(getattr(self.rec,'navigation',None),'specs',None)
                    and (o.facts.get('menu')=='repeat' or o.facts.get('facility_button') or o.facts.get('battle_button'))):
                allowed.add('dungeon_home')
            if changing:allowed.update({'dungeon_promotion','dungeon_world','dungeon_dimension_world','dungeon_list','dungeon_restart','dungeon_stop_confirm','dungeon_home','dungeon_map','dungeon_return'})
            if changing and o.state in {'dimension_running','dimension_finished'}:
                # 2026-11-10 23:51 account3: '죽던' on the Inferas window was refused
                # here. The user's choice stops that batch; its exit settles rewards.
                allowed.add(o.state)
                self.dimension_cycle.task.update(enabled=False,phase='background_for_world_arena',
                                                 user_stopped=True,inflight=False)
                self.dimension_cycle.save()
            if action=='purchase':allowed.update({'charge_method','shop'})
            if changing:
                if o.state in {'exploration_result_closed','exploration_result_open','exploration_preparation'}:
                    allowed.add(o.state)
                elif self.exploration_cycle.active and (o.state.startswith('exploration_')
                                                        or o.state in {'charge_method','shop'}):
                    allowed.add(o.state)
            if (changing and o.state not in allowed
                    and (o.state.startswith(('arena_','tower_','world_arena_','exploration_','dimension_'))
                         or o.state in {'charge_method','shop','purchase_confirm','dungeon_energy_notice'})):
                # 2026-11-12 user: requests from Arena / World Arena / Trial /
                # dimension / shop screens were refused here. These screens have
                # a verified way home; return there first, then change dungeon.
                self.activity.request(command_id,action,callback,**activity_options);return
            if o.state not in allowed:raise ValueError(self.name+': 현재 화면을 확인하지 못했습니다. 게임에서 연속전투 창을 열고 다시 요청해 주세요.')
            if action=='restart' and o.state=='running':
                callback(command_id,'succeeded',self.name+': 이미 자동전투 중이라 현재 전투를 유지합니다');return
            self.resume(allow_dungeon=changing)
            if changing:
                self.set_channel_repeat_batch()
                self.store.flag(self.id,'dungeon_change_pending',action.split(':',1)[1])
            self.remote_ticket={'id':command_id,'action':action,'callback':callback,'phase':'requested','expires':time.monotonic()+(300 if changing else 120)}
            if changing and str(command_id).startswith('morning-'):self.remote_ticket['initial']=True
            if channel_repeat and changing:
                self.remote_ticket['channel_repeat'] = True
                from .world_arena_live import day
                today = day()
                observed_at = self.ameria_snapshot.get('updated')
                if (action == 'dungeon:dragon' and self.account.get('ameria_run_day') == today
                        and self.ameria_snapshot.get('count') == 0 and observed_at
                        and datetime.fromtimestamp(observed_at, ZoneInfo('Asia/Seoul')).date().isoformat() == today):
                    self.ameria_standard_dungeon_day = today
                    self.store.flag(self.id, 'ameria_standard_dungeon_day', today)
                    self._ameria_missing_frames = 0
                    self._ameria_missing_since = None

    def resume(self, allow_dungeon=False):
        with self.control:
            if self.emergency.is_set():
                raise ValueError('긴급정지 상태입니다. 관리자에서 재개 또는 모두 재개를 눌러 주세요.')
            unresolved = self.store.unresolved(self.id)
            if any(row[1] == 'purchase' for row in unresolved):
                if self.restore_purchase():
                    return
                raise ValueError('구매 결과 확인이 필요합니다. 구매 내역을 확인해 주세요.')
            activity=getattr(self,'activity',None)
            if activity and self.reason == 'ameria_complete' and not activity.active:
                activity.task = {}
                activity.save()
            if activity and activity.active and activity.task.get('goal')=='pause' and not allow_dungeon:
                activity.task['enabled']=False;activity.save()
                self.tower_cycle.task.pop('stop_requested',None);self.tower_cycle.save()
                if activity.callback:activity.callback(activity.task['id'],'cancelled',self.name+': 재개 요청으로 메인 복귀 정지 예약 취소')
            self.expected, self.operation, self.baseline = None, None, None
            self.channel_charge_route=False
            if unresolved:
                self.operation = unresolved[0][0]
                self.recovering_sale = True
            self.unrecognized_since = self.loading_since = None
            self.last_signature, self.streak, self.planned_signature = None, 0, None
            self.navigation_attempt = None
            self.reason = ''
            self.recovery_signature, self.recovery_streak = None, 0
            self.store.flag(self.id,'manual_pause',False)
            self.arena_cycle.on_resume()
            if getattr(self,'tower_cycle',None):self.tower_cycle.on_resume()
            self.resume_dimension_arena()
            self.promotion_since=None
            self.promotion_attempts=[]
            self.paused.clear()
            pending=self.store.flag(self.id,'dungeon_change_pending')
            if (pending and self.account.get('activity_mode')!='world_arena_only'
                    and not allow_dungeon and not self.remote_ticket and not self.activity.active):
                from .dungeons import normalize
                target=normalize(pending)
                self.remote_ticket={'id':'resume-'+self.id,'action':'dungeon:'+target,'phase':'requested',
                    'resume_only':True, # Reconcile current play; this is not a new 30-run/charge request.
                    'callback':lambda *args:None,'expires':time.monotonic()+3600}
            self.history.append((time.time(), '화면 재확인 · 자동 진행 재개'))

    def resume_dimension_arena(self):
        """2026-12-12 18:23 칸다소바: a paused Dimension Arena request must not hit its stall clock on the first frame
        back, and a Dimension Arena screen left without a request is settled instead of read as unknown."""
        darena=getattr(self,'dimension_arena',None)
        vision=getattr(self.rec,'darena',None)
        if darena is None:return
        if darena.active:
            darena.task['progress_at']=time.time();darena.save();return
        if vision is None:return
        try:
            vision.enabled=True
            image=self.device.observe() if hasattr(self.device,'observe') else self.device.capture()
            # 2026-12-17 16:54 희옥: resumed on the shared arena picker (아레나/월드 아레나/차원 아레나 cards), which the
            # Dimension Arena vision reads as 'darena_choice'. The adopted leftover made the World Arena batch wait for
            # it ('차원아레나 날개 소모가 끝나면') while the World Arena preflight owned that screen, so the leftover never
            # ticked and nothing moved. The picker holds nothing to settle; normal management leaves it.
            state=self.rec.recognize(image).state
            if state.startswith('darena_') and state!='darena_choice':darena.adopt_leftover()
        except Exception:
            LOG.exception('%s dimension arena leftover check failed',self.id)
        finally:
            vision.enabled=darena.active

    def adopt_running_dungeon(self,o,now,*,repeat_progress=None):
        """Reconcile an existing verified battle before automatic Arena work."""
        ticket=self.remote_ticket or {}
        action=ticket.get('action','')
        if (self.cfg.get('mode')!='live' or self.account.get('observation_only')
                or not action.startswith('dungeon:') or ticket.get('home_only')
                or ticket.get('phase')!='requested' or now>=ticket.get('expires',0)
                or self.paused.is_set() or self.emergency.is_set() or self.stop.is_set()
                or self.operation or self.store.unresolved(self.id)
                or self.activity.active or self.exploration_cycle.active
                or self.dimension_cycle.active or self.tower_cycle.active):return False
        target=action.split(':',1)[1]
        f=o.facts
        if (o.state!='running' or self.streak<self.cfg['stable_frames']
                or f.get('dungeon')!=target or f.get('battle_supported') is not True
                or f.get('difficulty')!=('5' if target=='raid' else 'hard')):return False
        maintenance=(ticket.get('initial') or ticket.get('resume_only')) and not ticket.get('channel_repeat')
        if not maintenance:
            progress=repeat_progress or {}
            count,total=progress.get('count'),progress.get('total')
            if (progress.get('source')=='building' or type(count) is not int
                    or type(total) is not int or total!=30 or not 0<=count<=total):return False
        self.store.flag(self.id,'dungeon',target)
        self.store.flag(self.id,'dungeon_change_pending',False)
        self.expected=None
        from .dungeons import label
        self.finish_remote('succeeded',self.name+': 진행 중인 '+label(target)+' 유지 · 현재 전투 확인')
        LOG.info('%s existing %s battle adopted before automatic activity; maintenance=%s',self.id,target,bool(maintenance))
        return True

    def restore_purchase(self):
        """Verify an interrupted purchase; never resend its purchase tap."""
        rows = self.store.unresolved(self.id)
        if len(rows) != 1 or rows[0][1] != 'purchase':
            return False
        oid = rows[0][0]
        baseline = self.store.purchase_context(oid) or {}
        if baseline.get('purpose')=='exploration':return False
        if baseline.get('purpose')=='world_boss':return self.world_boss.restore_purchase()
        first_image = (self.device.observe() if hasattr(self.device, 'observe') else self.device.capture())
        first = self.rec.recognize(first_image)
        second_image = (self.device.observe() if hasattr(self.device, 'observe') else self.device.capture())
        second = self.rec.recognize(second_image)
        if (first.state, first.facts) != (second.state, second.facts):
            return False
        def completed(o):
            return o.state == 'purchase_done' and o.facts.get('completed') in (True, 'true', '1')
        current_done = completed(second)
        proof = current_done
        if not proof and second.state in {'running', 'finished', 'sold', 'restart', 'shop'}:
            from PIL import Image
            for path in self.store.purchase_screenshots(self.id, oid):
                try:
                    with Image.open(path) as im:
                        proof = completed(self.rec.recognize(im.convert('RGB')))
                except (OSError, ValueError):
                    continue
                if proof:
                    break
        if not proof:
            return False
        self.last_image, self.last_seen = second_image, time.time()
        self.operation, self.baseline = oid, baseline
        self.last_action = 'confirm_purchase'
        if current_done:
            self.expected = {'purchase_done'}
        else:
            self.store.finish(oid, 'confirmed')
            self.operation = None
            self.recharge_confirmed = True
            self.expected = {'shop_after_purchase'} if second.state == 'shop' else None
        self.deadline = time.monotonic() + self.cfg['transition_timeout']
        self.last_signature, self.streak = None, 0
        self.reason = ''
        self.paused.clear()
        self.history.append((time.time(), '구매 완료 증거 확인 · 재구매 없이 재개'))
        return True

    @staticmethod
    def integer(facts, key):
        v = facts.get(key)
        if isinstance(v, bool) or v is None:
            raise ValueError(f'Missing numeric evidence: {key}')
        s = str(v).replace(',', '')
        if not s.isdigit():
            raise ValueError(f'Invalid numeric evidence: {key}')
        return int(s)

    # Normal Arena screens the World Arena entry router cannot leave by itself (the arena 'return' phase closes them).
    ARENA_INNER_SCREENS=frozenset({'arena_lobby','arena_rivals','arena_match','arena_preparation','arena_refresh_wait',
                                   'arena_no_wings','arena_match_result','arena_refresh_streak','arena_rival_result','arena_rival_not_ready','arena_rival_popup','arena_rival_confirm'})

    def world_start_wait_reason(self):
        """An explicit World Arena start waits for a running bounded activity.

        2026-11-18: the entry router took every tick while a normal/Dimension
        Arena drain, World Boss, Trial or exploration claim was on screen,
        found no entry route there and halted/paused the account after 90 s.
        Those activities end by themselves (wings 0, 3 runs, claim done); the
        Trial is asked to end at home. The newest request then enters."""
        arena=getattr(self,'arena_cycle',None);darena=getattr(self,'dimension_arena',None)
        boss=getattr(self,'world_boss',None);tower=getattr(self,'tower_cycle',None)
        exploration=getattr(self,'exploration_cycle',None)
        if darena is not None and darena.active:return '차원아레나 날개 소모가 끝나면 월드아레나로 이동합니다.'
        if arena is not None and arena.phase in ('probe','drain'):
            # 2026-11-27 20:16 user ("옥절이 실레나 돌리면서 성능개선 하라고.. 왜 아레나하는데"): an explicit World
            # Arena request outranks spending normal Arena wings. Outside a battle we started (pending_start) and
            # without an explicit Arena request, the drain closes its screens; World Arena enters from home.
            if not arena.pending_start and not arena.request:
                arena.set_phase('return');arena.started_at=time.monotonic()
                LOG.info('%s explicit World Arena request: normal Arena drain stopped, returning home',self.id)
                return '아레나 화면을 닫고 월드아레나로 이동합니다.'
            return '아레나 날개 소모가 끝나면 월드아레나로 이동합니다.'
        if arena is not None and arena.phase=='return' and self.state in self.ARENA_INNER_SCREENS:
            return '아레나 화면을 닫고 월드아레나로 이동합니다.'
        if arena is not None and arena.phase=='return' and not arena.request and not arena.pending_start:
            # 2026-11-28 11:22 account1: the drain stopped for World Arena (09:20) kept phase 'return' with its old
            # started_at through 2 h of World Arena; back in normal management it hit arena_cycle_timeout at once.
            # The Arena screens are closed here, so the stopped drain ends; a later probe starts a fresh cycle.
            arena.set_phase('');arena.started_at=0
        if boss is not None and boss.active:return '월드보스가 끝나면 월드아레나로 이동합니다.'
        if exploration is not None and exploration.active:return '탐색 보상 정리가 끝나면 월드아레나로 이동합니다.'
        if tower is not None and tower.active and tower.task.get('suspended_by')!='arena':
            if not tower.task.get('stop_requested'):tower.stop_at_home()
            return '시험의탑을 마을에서 정리한 뒤 월드아레나로 이동합니다.'
        return None

    PURCHASE_SCREENS=frozenset({'purchase_confirm','purchase_done','wb_purchase'})

    def watch_crystals(self,o):
        """2026-11-24 user: crystals seemed to be spent on 30-crystal charges. Every crystal
        reading is compared with the previous one; a drop of 20+ within 3 minutes of a
        purchase-confirm/done screen pauses the account (crystals off: nothing may be bought).
        Other drops (manual spending while the bot waits) are logged."""
        raw=str(o.facts.get('balance','')).replace(',','')
        now=time.monotonic()
        if o.state in self.PURCHASE_SCREENS:self._purchase_screen_at=now
        if not raw.isdigit():return False
        value=int(raw);prev=getattr(self,'_crystal_seen',None);self._crystal_seen=(value,now)
        if not prev or value>prev[0]-20 or now-prev[1]>1800:return False
        recent=now-getattr(self,'_purchase_screen_at',-1e9)<=180
        LOG.warning('%s crystals dropped %s -> %s (%s)',self.id,prev[0],value,
                    'after a purchase screen' if recent else 'no purchase screen seen; manual?')
        if recent and not self.crystal_spending_allowed():
            if self.explained_by_grant(prev[0]-value):return False
            from . import crystal_policy
            store=getattr(self,'store',None)
            if store is not None and crystal_policy.explain_tower_drop(store,self.id,prev[0]-value):
                LOG.info('%s crystal drop 60 = the Trial Tower II purchase',self.id);return False
            # 2026-12-15 23:24 옥절: during a Trial shortage the II charge (927 -> 867, energy 3 -> 205) was bought
            # while the bot was cancelling another prompt, and this guard paused the account. A drop of exactly the
            # II price while a Tower run is active is that allowed purchase (user rule 12-15).
            tower_cycle=getattr(self,'tower_cycle',None)
            if (store is not None and prev[0]-value==crystal_policy.TOWER_PRICE and tower_cycle is not None
                    and tower_cycle.active and crystal_policy.tower_recharge_ok(self.cfg,store,self.id)):
                crystal_policy.note_tower_purchase(store,self.id)
                d=store.flag(self.id,crystal_policy.TOWER_DAILY_FLAG) or {};d['drop_explained']=time.time()
                store.flag(self.id,crystal_policy.TOWER_DAILY_FLAG,d)
                LOG.info('%s crystal drop 60 during a Trial run = the Tower II charge (counted)',self.id);return False
            self.pause('crystal_drop_unexplained')
            return True
        return False

    def explained_by_grant(self,drop):
        """2026-12-02 08:52 다에: the user's '탐색 8시간' request bought IV (150) with its one-time grant, and this
        guard paused the account. A drop of exactly the IV price within 3 min of that grant being used is the
        authorised purchase (accepted once per grant); anything else still pauses."""
        from . import crystal_policy
        store=getattr(self,'store',None)
        if store is None:return False
        g=crystal_policy.current(store,self.id) or {}
        # User 2026-12-04 14:0x "탐색은 무조건": every exploration IV confirm is noted (crystal_policy daily record);
        # the 150 drop right after it is that purchase (accepted once per purchase).
        if crystal_policy.explain_exploration_drop(store,self.id,drop):
            if g.get('used_at') and not g.get('drop_explained'):
                g['drop_explained']=time.time();store.flag(self.id,crystal_policy.GRANT_FLAG,g)
            LOG.info('%s crystal drop 150 = the exploration IV purchase (restart, %s)',self.id,g.get('request_id') or 'no request')
            return True
        if (drop==150 and g.get('scope')=='exploration' and g.get('used_at')
                and time.time()-float(g['used_at'])<=180 and not g.get('drop_explained')):
            g['drop_explained']=time.time();store.flag(self.id,crystal_policy.GRANT_FLAG,g)
            LOG.info('%s crystal drop 150 = the exploration request purchase (grant %s)',self.id,g.get('request_id'))
            return True
        return False

    def crystal_spending_allowed(self):
        from . import crystal_policy
        return crystal_policy.allowed(self.cfg)

    def ameria_authorized(self):
        # Ameria refills are crystal purchases; with crystals off nothing authorizes one.
        if not self.crystal_spending_allowed():return False
        stamp = getattr(self, '_ameria_positive_at', None)
        return stamp is not None and 0 <= time.monotonic() - stamp <= 60

    def record_crystal_snapshot(self, facts):
        # Display only (2026-11-11 dashboard): crystals are read on shop and
        # purchase screens; remember the last value instead of hiding it.
        value = str(facts.get('balance', ''))
        home = getattr(self.rec, 'home_crystals', None) or {}
        if not value.isdecimal():
            if not home or home['updated'] <= (getattr(self, 'crystal_snapshot', None) or {}).get('updated', 0):
                return
            value = str(home['count'])
        snapshot = {'count': int(value), 'updated': time.time()}
        saved = getattr(self, 'crystal_saved', None) or {}
        self.crystal_snapshot = snapshot
        if snapshot['count'] != saved.get('count') or snapshot['updated'] - saved.get('updated', 0) >= 300:
            try:
                self.store.flag(self.id, 'crystal_snapshot', snapshot)
            except Exception:
                return   # display telemetry must never interrupt the worker
            self.crystal_saved = snapshot

    def record_ameria_snapshot(self, observation):
        self.record_crystal_snapshot(observation.facts)
        facts = observation.facts
        remaining = facts.get('ameria_remaining')
        if (facts.get('dungeon') != 'dragon' or facts.get('difficulty') != 'hard'
                or type(remaining) is not int or not 0 <= remaining <= 500):
            # 2026-11-11 user: the counter is also on the village bar and on
            # every repeat window. Display only; authorization keeps the
            # dragon-hard reading above. Covered layouts (promotion) excluded.
            if (observation.state not in {'dungeon_home','running','finished','sold','restart','dungeon_restart'}
                    or self.last_image is None or self.last_seen is None
                    or self.last_seen - getattr(self, '_ameria_display_at', 0) < 10):
                return
            self._ameria_display_at = self.last_seen
            from .ameria import read_display_remaining
            try:
                remaining = read_display_remaining(self.last_image, getattr(self.rec, 'energy_bank', None),
                                                   self.rec.path.parent)
            except Exception:
                return
            if type(remaining) is not int or not 0 <= remaining <= 500:
                return
            # Kept apart from ameria_snapshot, which also gates 용던 decisions.
            self.ameria_display = {'count': remaining, 'updated': self.last_seen}
            saved_display = self.ameria_display_saved
            if remaining != saved_display.get('count') or self.last_seen - saved_display.get('updated', 0) >= 60:
                self.store.flag(self.id, 'ameria_display_snapshot', self.ameria_display)
                self.ameria_display_saved = self.ameria_display
            return
        # Persist only display telemetry. Recharge authorization remains in memory.
        updated = self.last_seen
        if updated is None:
            return
        snapshot = {'count': remaining, 'updated': updated}
        self.ameria_snapshot = snapshot
        saved = self.ameria_saved
        if remaining != saved.get('count') or updated - saved.get('updated', 0) >= 60:
            self.store.flag(self.id, 'ameria_snapshot', snapshot)
            self.ameria_saved = snapshot

    def observe_ameria(self, observation):
        from . import blessing_mode
        if blessing_mode.observe(self,observation):return
        from .world_arena_live import day
        today = day()
        if self.account.get('ameria_run_day') != today or self.ameria_standard_dungeon_day == today:
            self._ameria_positive_at = None
            return
        state, facts = observation.state, observation.facts
        ticket = self.remote_ticket or {}
        verified_dragon_start = (ticket.get('action') == 'dungeon:dragon' and
            state in {'restart','dungeon_restart'} and facts.get('dungeon') == 'dragon' and
            facts.get('difficulty') == 'hard' and str(facts.get('repeat')) == '30')
        if verified_dragon_start:
            remaining = facts.get('ameria_remaining')
            self._ameria_positive_at = (time.monotonic()
                if type(remaining) is int and 0 < remaining <= 500 else None)
            return
        if ticket.get('action') == 'dungeon:dragon':
            if state == 'dungeon_energy_notice':
                if (ticket.get('phase') == 'selected' and self.last_action == 'choose_hard'
                        and facts.get('dungeon') == 'dragon' and facts.get('difficulty') == 'hard'):
                    remaining = facts.get('ameria_remaining')
                    self._ameria_positive_at = (time.monotonic()
                        if type(remaining) is int and 0 < remaining <= 500 else None)
                elif ticket.get('phase') != 'started' or self.last_action != 'start' or facts.get('ameria_remaining') == 0:
                    self._ameria_positive_at = None
                return
            if (state == 'unknown' and ticket.get('phase') == 'started'
                    and self.last_action == 'start' and self.expected):
                return
        if state == 'charge_method' and facts.get('dungeon') == 'dragon' and facts.get('difficulty') == 'hard':
            remaining = facts.get('ameria_remaining')
            if type(remaining) is int:
                self._ameria_positive_at = time.monotonic() if 0 < remaining <= 500 else None
                if self._ameria_positive_at is not None:
                    self._ameria_missing_frames = 0
                    self._ameria_missing_since = None
        if state in {'energy_required','charge_method','shop','purchase_confirm','purchase_done'}:
            return
        if (state in {'unknown','running','finished'} and
                self.last_action in {'open_charge','charge_shop','select_product','confirm_purchase'}
                and self.expected and self.expected & {'charge_method','shop','purchase_confirm','purchase_done'}
                and facts.get('ameria_remaining') != 0):
            return
        self._ameria_positive_at = None
        if (state not in {'running','finished','sold'} or facts.get('dungeon') != 'dragon'
                or facts.get('difficulty') != 'hard' or self.remote_ticket or self.activity.active):
            return
        remaining = facts.get('ameria_remaining')
        if type(remaining) is int and 0 < remaining <= 500:
            self._ameria_missing_frames = 0
            self._ameria_missing_since = None
            self._ameria_positive_at = time.monotonic()
            return
        if self.operation or self.store.unresolved(self.id):
            return
        if remaining == 0:
            goal = 'ameria_complete'
        else:
            self._ameria_missing_frames = getattr(self, '_ameria_missing_frames', 0) + 1
            now = time.monotonic()
            self._ameria_missing_since = getattr(self, '_ameria_missing_since', None) or now
            if now - self._ameria_missing_since < 12:
                return
            goal = 'ameria_counter_unverified'
        self.activity.request(goal+'-'+self.id, goal, lambda *args: None)

    def set_channel_repeat_batch(self,command_id=None,target=None):
        self.channel_repeat_batch={'id':command_id,'target':target} if command_id else {}
        self.channel_charge_route=False
        self.store.flag(self.id,'channel_repeat_batch',self.channel_repeat_batch)

    def channel_repeat_charge(self,o):
        # User 2026-11-18: a channel continuous-battle request no longer buys energy.
        if not self.crystal_spending_allowed():return False
        if self.ameria_authorized():return False
        ticket=self.remote_ticket or {}
        if o.state in {'dungeon_energy_notice','charge_method','energy_required'}:
            return bool(ticket.get('channel_repeat') and ticket.get('phase') in {'selected','started'})
        return bool(self.channel_repeat_batch and o.state in {'running','finished','sold'}
                    and o.facts.get('dungeon')==self.channel_repeat_batch.get('target')
                    and o.facts.get('difficulty')==('5' if o.facts.get('dungeon')=='raid' else 'hard')
                    and o.facts.get('battle_supported') is not False)

    def charge_return_states(self):
        states = {'running', 'finished', 'sold', 'restart'}
        if self.tower_charge_authorized():
            states.update({'tower_preparation','tower_map','tower_summary','tower_result','tower_battle','energy_required'})
        if self.channel_charge_route or (self.remote_ticket or {}).get('ameria_shortage_return'):
            states.update({'dungeon_list', 'dungeon_restart', 'dungeon_energy_notice'})
        return states

    def recharge_floor(self):
        if self.tower_charge_authorized():return 60
        if self.ameria_authorized():return 90
        if self.channel_charge_route:return 200
        return max(2000 if self.cfg.get('input_backend')=='mumu_direct' else 90,
                   self.cfg.get('recharge_min_crystals',90))

    def tower_charge_authorized(self):
        # 2026-12-15 23:2x user "시탑한정으로 60개 크리스탈로 계속번충하도록 해요 노말, 하드대상": the Trial II
        # (200/60) is allowed during a Tower shortage even with crystals off (crystal_policy.tower_recharge_ok).
        tower=getattr(self,'tower_cycle',None)
        if not (tower and tower.active and tower.task.get('energy_detour')):return False
        if self.crystal_spending_allowed():return True
        from . import crystal_policy
        store=getattr(self,'store',None)
        return store is not None and crystal_policy.tower_recharge_ok(self.cfg,store,self.id)

    def check_charge(self, facts, verify_balance=True):
        if not self.crystal_spending_allowed() and not self.tower_charge_authorized():
            raise ValueError('crystal_spending_disabled')
        from . import blessing_mode
        if blessing_mode.consuming(self) and not self.ameria_authorized():
            raise ValueError('아메리아 축복 잔량을 먼저 확인해야 합니다.')
        tower=self.tower_charge_authorized()
        product,gain,price=('II',200,60) if tower else ('III',300,90)
        remote=self.remote_ticket and self.remote_ticket['action']=='purchase' and self.remote_ticket['phase'] in {'requested','opening'}
        if self.integer(facts, 'energy') >= 100 and not remote:
            raise ValueError('Energy is 100 or more; automatic purchase blocked')
        c = self.account.get('recharge', {})
        if not c.get('enabled') and not remote and not self.channel_charge_route and not self.ameria_authorized() and not tower:
            raise ValueError('Automatic recharge disabled')
        if str(facts.get('product')) != product or self.integer(facts, 'gain') != gain or self.integer(facts, 'price') != price:
            raise ValueError('Unverified recharge product or price')
        balance=(self.integer(facts,'balance') if verify_balance or 'balance' in facts else
                 (self.baseline or {}).get('balance'))
        if (verify_balance or tower or self.recharge_floor()>90 or self.ameria_authorized()) and (type(balance) is not int or balance<self.recharge_floor()):
            raise ValueError('Insufficient crystals')
        n, used = self.store.usage(self.id, self.period())
        if not remote and not tower and not self.ameria_authorized() and ((c.get('max_count') is not None and n + 1 > c['max_count']) or
                           (c.get('max_crystals') is not None and used + 90 > c['max_crystals'])):
            raise ValueError('Recharge limit exceeded')

    def block_crystal_recharge(self):
        if self.crystal_blocked:return
        self.store.flag(self.id,'crystal_blocked',True)
        self.crystal_blocked=True
        self.balance_probe_due=False
        self.next_balance_probe=time.time()+300
        self.store.flag(self.id,'next_balance_probe',self.next_balance_probe)
        if not self.crystal_spending_allowed():return   # policy block, not a shortage
        data={'kind':'management_pause','name':self.name,'reason':'Insufficient crystals',
              'state':self.state,'paused':False,'recognition':self.frame}
        eid=self.store.event(self.id,data)
        self.notifier.submit(eid,self.id,data)

    def confirm_crystal_balance(self, facts):
        if not self.crystal_spending_allowed():return
        if not self.channel_charge_route and self.integer(facts,'balance')>=self.recharge_floor() and self.crystal_blocked:
            self.store.flag(self.id,'crystal_blocked',False)
            self.crystal_blocked=False
            self.balance_probe_due=False
            LOG.info('%s crystal balance verified; automatic recharge block cleared',self.id)

    def arena_refresh_view(self):
        """User 2026-11-13: per-account '대전' list refresh countdown for the manager."""
        a=self.arena_cycle
        from .arena import MATCH_REFRESHES_BEFORE_AMIR
        m=getattr(a,'match_scan',None) or {}
        if m.get('amir') or (getattr(a,'phase','')!='drain' and not m.get('refresh_ready_wall')):return {}
        return {'ready_at':m.get('refresh_ready_wall'),'count':m.get('refreshes',0),'max':MATCH_REFRESHES_BEFORE_AMIR,
                'source':m.get('refresh_source'),'read_at':m.get('refresh_read_at')}

    def hold_blocks_restart(self, o):
        from .arena import ENERGY_HOLD_RESUME
        from . import blessing_mode
        completed=blessing_mode.idle(self)
        if blessing_mode.entering(self):return False
        # The automatic idle re-entry ticket ('initial') is what opens the
        # repeat window; it does not authorize a restart below the hold level.
        if (not getattr(self.arena_cycle,'energy_hold',None) and not completed) or (self.remote_ticket and not self.remote_ticket.get('initial')):
            return False
        energy=str(o.facts.get('energy',''))
        if (completed and not energy.isdecimal() and self.energy_seen is not None
                and 0<=time.time()-self.energy_seen<=60):
            energy=str(self.last_energy)
        return not (energy.isdecimal() and int(energy)>=ENERGY_HOLD_RESUME)

    REPEAT_BOX_SETTLE_SECONDS=3.0

    def repeat_box_ready(self):
        """2026-11-13 09:10 account2: the x10 box was tapped five times in 3 s
        (each tap toggles it). Tap once, then wait for the screen to show it."""
        now=time.monotonic()
        if now-getattr(self,'_repeat_box_at',-1e9)<self.REPEAT_BOX_SETTLE_SECONDS:return False
        self._repeat_box_at=now
        return True

    def plan(self, o):
        s, f = o.state, o.facts
        if s=='finished' and f.get('rune_full') in (True,'true','1'):
            if not self.account.get('sale_conditions_confirmed'):
                raise ValueError('Selection-sale conditions not confirmed')
            return 'open_sell', {'sell_select'}
        from . import blessing_mode
        if (blessing_mode.consuming(self) and s in {'restart','dungeon_restart'}
                and not self.ameria_authorized()):
            if (blessing_mode.entering(self) and not self.remote_ticket
                    and not self.activity.active and not self.operation and not self.store.unresolved(self.id)
                    and not self.paused.is_set() and not self.emergency.is_set() and not self.stop.is_set()
                    and f.get('dungeon')==blessing_mode.task(self).get('target')
                    and preparation_verified(f) and str(f.get('repeat'))=='30'):
                # Restore the persisted mode's preparation after manager restart.
                # No new channel batch or recharge permission is created here.
                self.remote_ticket={'id':'blessing-recover-'+self.id,'action':'dungeon:'+f['dungeon'],
                    'phase':'selected','initial':True,'callback':lambda *a:None,
                    'expires':time.monotonic()+300}
            return None
        ameria=self.ameria_authorized()
        tower=self.tower_charge_authorized()
        channel_repeat=self.channel_repeat_charge(o)
        if (s in {'running','finished','sold'} and getattr(self,'_ameria_missing_frames',0)
                and f.get('dungeon')=='dragon' and not self.activity.active):
            return None
        changing=bool(self.remote_ticket and self.remote_ticket['action'].startswith('dungeon:'))
        if s=='dungeon_home' and self.remote_ticket and self.remote_ticket['action'] in {'purchase','restart'}:
            if f.get('battle_button'):return 'open_active_battle', {'running','finished','sold'}
            if f.get('menu')=='repeat':return 'open_repeat', {'running','finished','sold','dungeon_world'}
            if f.get('facility_button'):return 'select_battle_facility', {'dungeon_home'}
            return 'wait',None
        if (s=='dungeon_restart' and not changing and f.get('dungeon') in ABYSS_DUNGEONS
                and preparation_verified(f)):
            # 2026-11-13 accounts 2/3: the game cleared the '30회 연속 전투' box
            # (button 'x10'); the restart was refused and timed out. Re-check
            # the box, then start once the preparation reads 30 again.
            if str(f.get('repeat'))=='10':
                return ('set_repeat_30', {'restart','dungeon_restart'}) if self.repeat_box_ready() else None
            if str(f.get('repeat'))=='30':
                return 'start', {'running','energy_required','charge_method','battle_continue_confirm'}
        if s in {'dungeon_world','dungeon_list','dungeon_stop_confirm','dungeon_restart','dungeon_home','dungeon_map','dungeon_return'}:
            raise ValueError('dungeon_selection_required')
        if s in {'running', 'finished', 'sold'} and not changing:
            task=self.tower_cycle.task
            sale_first=bool(f.get('dimension_sale_context') or (task.get('service') and not task.get('service_sale_verified') and s in {'finished','sold'}))
            low = 'energy' in f and self.integer(f, 'energy') < 100
            shortage = ('energy' not in f and not self.recharge_confirmed and f.get('energy_shortage') in (True, 'true', '1'))
            if (not sale_first and self.crystal_blocked and self.crystal_spending_allowed() and not ameria and not channel_repeat and not self.remote_ticket and not self.operation
                    and (self.balance_probe_active or self.balance_probe_due or ((low or shortage) and time.time()>=self.next_balance_probe))):
                self.balance_probe_active=True
                self.balance_probe_due=False
                self.next_balance_probe=time.time()+300
                self.store.flag(self.id,'next_balance_probe',self.next_balance_probe)
                return 'open_charge', {'charge_method','shop'}
            if not sale_first and (low or shortage) and self.crystal_spending_allowed() and (ameria or channel_repeat or (self.account.get('recharge', {}).get('enabled') and not self.crystal_blocked)):
                self.rec.validate_live(self.account.get('sale_conditions_confirmed'), True)
                n, used = self.store.usage(self.id, self.period())
                c = self.account['recharge']
                if not ameria and ((c.get('max_count') is not None and n >= c['max_count']) or
                        (c.get('max_crystals') is not None and used + 90 > c['max_crystals'])):
                    raise ValueError('Recharge limit exceeded')
                return 'open_charge', {'charge_method', 'shop'}
        if s == 'running':
            return None
        if s == 'finished':
            if not changing and f.get('energy_shortage') in (True, 'true', '1') and ('energy' not in f or self.integer(f, 'energy') < 100):
                if (self.crystal_spending_allowed() and not ameria and not channel_repeat
                        and not self.account.get('recharge', {}).get('enabled')):
                    raise ValueError('energy_recharge_setup_required')
                self.rec.validate_live(self.account.get('sale_conditions_confirmed'), True)
            if not self.account.get('sale_conditions_confirmed'):
                raise ValueError('Selection-sale conditions not confirmed')
            return 'open_sell', {'sell_select'}
        if s == 'sell_select':
            if self.integer(f, 'targets') == 0:
                return 'cancel_sell', {'finished_no_sale'}
            return 'sell', {'sell_confirm'}
        if s == 'sell_confirm':
            if f.get('sale_confirmed') not in (True, 'true', '1'):
                raise ValueError('Sale confirmation evidence missing')
            return 'confirm_sell', {'sold', 'sale_warning'}
        if s == 'sale_warning':
            if not self.operation or f.get('warning_confirmed') not in (True, 'true', '1'):
                raise ValueError('추적 중인 판매의 추가 확인창이 아닙니다')
            if f.get('dont_show_label') in (True, 'true', '1') and f.get('dont_show_state') == 'unchecked':
                # 2026-11-19 20:50 account2/3 (user rule): the legendary artifact
                # warning carries '오늘 하루 다시보지 않기'. Tick it once for this
                # sale, give the tick up to 2 s to show, then sell (예) anyway.
                tick = getattr(self, 'sale_dont_show_tap', None)
                if not tick or tick[0] != self.operation:
                    return 'check_sale_warning_dont_show', {'sale_warning'}
                if time.monotonic() - tick[1] < self.SALE_DONT_SHOW_WAIT:
                    return None
            return 'confirm_sale_warning', {'sold'}
        if s == 'sold':
            # Older SOLD stamps do not prove that new rewards were sold.
            return 'open_sell', {'sell_select'}
        if s == 'battle_continue_confirm':
            if f.get('remember_state')!='checked':return 'wait',None
            if f.get('confirmed') not in (True, 'true', '1'):
                raise ValueError('Battle continuation confirmation evidence missing')
            return 'confirm_start', {'running', 'energy_required', 'charge_method'}
        if s == 'restart':
            if getattr(getattr(self.rec,'navigation',None),'specs',None) and not preparation_verified(f):
                raise ValueError('dungeon_target_unverified')
            if f.get('dungeon')=='raid':
                from .raid import transition as raid_transition
                return raid_transition(self,o,'raid')
            if self.integer(f, 'repeat') != 30:
                raise ValueError('Repeat count is not 30')
            return 'start', {'running', 'energy_required', 'charge_method', 'battle_continue_confirm'}
        if s == 'energy_required':
            if not self.crystal_spending_allowed() and not tower:
                # The popup offers only the charge route; the shop is closed
                # unbought there and the energy hold takes over.
                return 'open_charge', {'charge_method', 'shop'}
            if self.crystal_blocked and not tower and not ameria and not channel_repeat:
                if time.time()<self.next_balance_probe:raise ValueError('Insufficient crystals')
                self.balance_probe_active=True
                self.next_balance_probe=time.time()+300
                self.store.flag(self.id,'next_balance_probe',self.next_balance_probe)
            return 'open_charge', {'charge_method', 'shop'}
        if s == 'charge_method':
            return 'charge_shop', {'shop'}
        if s == 'shop':
            if not self.crystal_spending_allowed() and not tower and not self.operation:
                self.baseline=None;self.balance_probe_active=False
                self.no_crystal_shop_close=True
                self.tower_shop_unbought=True
                return 'close_shop', self.charge_return_states()|{'dungeon_list','dungeon_restart','dungeon_energy_notice','dungeon_home'}
            if ('energy' in f and self.integer(f,'energy')>=100 and not self.operation
                    and not (self.remote_ticket and self.remote_ticket['action']=='purchase')):
                # Enough energy authorizes closing, never an unverified purchase.
                self.baseline=None;self.balance_probe_active=False
                return 'close_shop', {'running','finished','sold','restart'}
            if self.balance_probe_active and not tower and not ameria and not self.channel_charge_route and 'balance' in f:
                # A balance probe never purchases, even after funds recover.
                if self.integer(f,'balance')<self.recharge_floor():self.block_crystal_recharge()
                self.baseline=None
                return 'close_shop', {'running','finished','sold','restart'}
            if 'balance' in f and self.integer(f,'balance') < self.recharge_floor() and not self.operation:
                self.baseline=None
                self.tower_shop_unbought=True
                if self.channel_charge_route:
                    return 'close_shop', self.charge_return_states()
                self.block_crystal_recharge()
                if self.remote_ticket:self.finish_remote('failed',self.name+': 크리스탈 부족 · 구매 없이 상점을 닫습니다.')
                return 'close_shop', {'running','finished','sold','restart'}
            if self.crystal_blocked and not tower and not ameria and not self.channel_charge_route and not self.remote_ticket and not self.operation:
                self.baseline=None
                return 'close_shop', {'running','finished','sold','restart'}
            if 'energy' not in f and not self.operation:
                product,gain,price=('II',200,60) if tower else ('III',300,90)
                if (str(f.get('product')) != product or self.integer(f, 'gain') != gain
                        or self.integer(f, 'price') != price):
                    raise ValueError('Unverified recharge product or price')
                # Startup/manual opening may leave a shop with unreadable
                # telemetry. Close it without purchase and re-read the dungeon.
                self.baseline = None
                return 'close_shop', {'running', 'finished', 'sold', 'restart'}
            if self.integer(f, 'energy') >= 100 and not self.remote_ticket:
                self.baseline = None
                return 'close_shop', {'running', 'finished', 'sold', 'restart'}
            self.check_charge(f)
            self.baseline = {'balance': self.integer(f, 'balance'), 'energy': self.integer(f, 'energy')}
            if tower:self.baseline.update(purpose='tower',product='II',gain=200,price=60)
            return 'select_product', {'purchase_confirm'}
        if s == 'purchase_confirm':
            if not self.crystal_spending_allowed() and not tower and not self.operation:
                self.baseline = None
                return 'cancel_purchase', {'shop'}
            if self.integer(f, 'energy') >= 100 and not self.remote_ticket:
                self.baseline = None
                return 'cancel_purchase', {'shop_after_purchase'}
            if not self.baseline:
                return 'cancel_purchase', {'shop'}
            self.check_charge(f, verify_balance=False)
            self.baseline['energy'] = self.integer(f, 'energy')
            return 'confirm_purchase', {'purchase_done'}
        if s == 'purchase_done':
            if not self.operation:
                if not self.store.unresolved(self.id) and f.get('completed') in (True, 'true', '1'):
                    return 'close_purchase', {'shop_after_purchase'}
                raise ValueError('No tracked purchase to verify')
            if f.get('completed') not in (True, 'true', '1'):
                raise ValueError('Purchase completion evidence missing')
            return 'close_purchase', {'shop_after_purchase'}
        if s in {'arena_notice','arena_server_notice','arena_victory','arena_match_result','arena_battle_paused','arena_rival_result',
                 'arena_rival_not_ready','arena_rival_popup','arena_rival_confirm'}:
            # 2026-11-11 QA (account3 08:46 arena_notice on the way to World
            # Arena; account2 arena_victory): dismissal-only arena screens seen
            # outside an arena cycle. Close them with the arena's own verified
            # tap; anything that starts a battle still has no rule here.
            if s=='arena_notice':
                name,xy=(('arena_notice_close',f.get('close_xy')) if f.get('today_checked')
                         else ('arena_notice_today',f.get('today_xy')))
            else:
                name,xy=f.get('arena_action'),f.get('arena_xy')
            if name and xy and hasattr(self,'arena_cycle'):
                self.arena_cycle.tap(o,name,xy,time.monotonic())
                return None
        raise ValueError(f'No recovery rule for {s}')

    def tick(self, now=None):
        # Resume cannot reset a transition while an old capture/input is in flight.
        asked=time.perf_counter()   # perf_counter: timing only, never the loop's monotonic clock
        with self.control, (self.device.transaction() if hasattr(self.device, 'transaction') else nullcontext()):
            self.perf_note('lock',time.perf_counter()-asked)
            self._tick(now)

    def perf_note(self,name,seconds):
        """2026-12-15 design 41 (user "아니 0.5초맞아요? 아직도 왜이렇게 느려요"): per-account tick timing,
        one log line a minute (p50/p90 ms), so a slow step is measured instead of guessed."""
        try:
            perf=self.__dict__.setdefault('_perf',{'since':time.perf_counter()})
            perf.setdefault(name,[]).append(seconds*1000)
            if name=='gap' and time.perf_counter()-perf['since']>=60:
                q=lambda v:'%d/%d'%(sorted(v)[len(v)//2],sorted(v)[min(len(v)-1,int(len(v)*.9))])
                LOG.info('%s tick ms p50/p90 (%d ticks, state=%s): %s',self.id,len(perf.get('gap',[])),getattr(self,'state',None),
                         ' '.join('%s=%s'%(k,q(v)) for k,v in perf.items() if k!='since' and v))
                self._perf={'since':time.perf_counter()}
        except Exception:
            pass

    def capture_for_report(self):
        """Explicit screen request: one reveal/capture, no game clicks or OCR.

        Bound lock admission so Kakao cannot wait behind an entire game tick.
        Passive capture is permitted during RTA. Focus-changing capture waits
        only for the short actual input lease, never for the entire match.
        """
        if not self.control.acquire(timeout=.25):return False
        lock=getattr(getattr(self.device,'coordinator',None),'lock',None)
        acquired=False
        try:
            if hasattr(self.device,'observe_passive'):
                if lock is not None:
                    acquired=lock.acquire(timeout=.05)
                    if not acquired:return False
                image=None
                try:
                    image=self.device.observe_passive()
                except WindowsInputError:
                    pass  # A covered window needs the explicit focus path.
                finally:
                    if acquired:lock.release();acquired=False
                if image is not None:
                    self.last_image=image;self.last_image_seen=time.time();self.observation_error=''
                    self.cache_report_image();return True
            coordinator=getattr(self.device,'coordinator',None)
            deadline=time.monotonic()+.25
            while coordinator and coordinator.yields(self.id):
                if time.monotonic()>=deadline:return False
                time.sleep(.01)
            if lock is not None:
                acquired=lock.acquire(timeout=.25)
                if not acquired:return False
            try:
                # Explicit camera requests always foreground the bound game
                # before grabbing pixels, even if sparse window probes looked
                # visible. Disarm the input frame: this path never taps.
                image=self.device.capture()
                if hasattr(self.device,'frame'):self.device.frame=None
            except (WindowsInputError,ADBConnectionError) as exc:
                self.observation_error=str(exc);return False
            self.last_image=image;self.last_image_seen=time.time();self.observation_error=''
            self.cache_report_image()
            return True
        finally:
            if acquired:lock.release()
            self.control.release()

    def observe_during_priority(self):
        """Keep pictures/progress current while another account sends input.

        No focus, clicks, full OCR or transaction/state-machine transitions.
        In particular this never acknowledges a purchase or sale.
        """
        now=time.monotonic()
        if now<getattr(self,'next_priority_observation',0) or not hasattr(self.device,'observe_passive'):return False
        self.next_priority_observation=now+.25
        if not self.control.acquire(blocking=False):return False
        lock=getattr(getattr(self.device,'coordinator',None),'lock',None);acquired=False
        try:
            if lock is not None:
                acquired=lock.acquire(timeout=.025)
                if not acquired:return False
            try:image=self.device.observe_passive()
            except WindowsInputError:return False
            finally:
                if acquired:lock.release();acquired=False
            self.last_image=image;self.last_image_seen=time.time()
            reader=getattr(self.rec,'read_progress',None)
            if reader and self.state in {'running','finished','sold'}:self.record_progress(reader(image))
            return True
        finally:
            if acquired:lock.release()
            self.control.release()

    def cache_report_image(self):
        if not self.account.get('observation_only') or self.last_image is None:return
        root=Path(self.cfg['data_dir'])/'screen-cache';root.mkdir(parents=True,exist_ok=True)
        base=root/self.id;temp=root/(self.id+'.tmp.png')
        self.last_image.save(temp,'PNG');temp.replace(base.with_suffix('.png'))
        meta=root/(self.id+'.tmp.json')
        meta.write_text(json.dumps({'account':self.id,'captured_at':self.last_image_seen,'visibility_revision':2}),encoding='utf8')
        meta.replace(base.with_suffix('.json'))

    def check_recovery(self, now=None):
        # Observe a paused account without input. Only transient recognition or
        # transition failures recover; explicit stops and purchase hazards stay latched.
        with self.control:
            if self.account.get('activity_mode')=='world_arena_only':
                # Explicit resume owns this mode. Ordinary recovery must never
                # restart an old dungeon, arena, sale, or exploration job.
                return
            realtime = now is None
            now = time.monotonic() if realtime else now
            if hasattr(self.rec,'exploration'):
                self.rec.exploration.enabled=self.exploration_cycle.active
                self.rec.exploration.resource_probe=bool(self.exploration_cycle.task.get('funds_wait'))
            if hasattr(self.rec,'darena'):
                self.rec.darena.enabled=self.dimension_arena.active
            missing_numeric = self.reason.startswith('Missing numeric evidence: ')
            if self.reason=='Insufficient crystals':self.block_crystal_recharge()
            pending_purchase = any(row[1] == 'purchase' for row in self.store.unresolved(self.id))
            if self.recovery_streak == 0 and now < self.next_recovery_check:
                return
            self.next_recovery_check=now+self.cfg.get('recovery_check_seconds',60)
            reward_stalled=self.reason=='tower_reward_unverified'
            trial_recoverable=self.reason in {'tower_unknown_screen','tower_result_unverified','tower_preparation_unverified',
                'tower_background_return_unverified','tower_background_open_unverified','tower_retry_controls_unverified'}
            reveal_recovery=bool((trial_recoverable or reward_stalled or self.reason in {'unknown_screen_persisted','arena_navigation_unverified','windows_window_missing','windows_window_obscured',
                'windows_window_minimized','windows_focus_denied','windows_focus_changed','windows_geometry_changed','remote_command_timeout','Insufficient crystals',
                'exploration_screen_unverified','exploration_transition_unverified'}) and not self.store.flag(self.id,'manual_pause')
                and not self.emergency.is_set() and not self.operation and not self.store.unresolved(self.id))
            try:
                image = (self.device.observe() if reveal_recovery and hasattr(self.device,'observe') else
                         self.device.observe_passive() if hasattr(self.device, 'observe_passive') else
                         self.device.observe() if hasattr(self.device, 'observe') else self.device.capture())
            except (ADBConnectionError, WindowsInputError) as exc:
                self.recovery_streak = 0
                self.observation_error=str(exc)
                quick=(isinstance(exc,WindowsInputError) and self.last_seen is None
                       and not getattr(self,'initial_capture_retry_used',False))
                if quick:self.initial_capture_retry_used=True
                self.next_recovery_check = now + (1 if quick else self.cfg.get('recovery_check_seconds', 60))
                return
            o = self.rec.recognize(image)
            self.last_recovery_check = time.time()
            self.last_image, self.last_seen = image, time.time()
            self.state = o.state
            self.frame = {'state': o.state, 'facts': o.facts, 'evidence': o.evidence}
            self.observation_error=''
            self.observed_activity={'state':o.state,'facts':dict(o.facts),'updated':self.last_seen}
            self.arena_cycle.record_wings(o.facts)
            self.record_ameria_snapshot(o)
            if (o.state=='rune_inventory_full' and self.reason!='rune_inventory_full'
                    and not self.store.flag(self.id,'manual_pause')):
                # 2026-11-09: name the real cause instead of an unknown screen.
                self.reason='rune_inventory_full';self.recovery_streak=0
                self.history.append((time.time(),'정지: rune_inventory_full'))
                return
            if self.exploration_cycle.recover(o):return
            if self.reason=='exploration_funds_wait':
                if (not self.store.flag(self.id,'manual_pause') and not self.emergency.is_set()
                        and not self.operation and not self.store.unresolved(self.id) and o.state=='dungeon_home'):
                    balance=o.facts.get('exploration_balance');energy=o.facts.get('energy');wings=o.facts.get('wings')
                    from .exploration import MIN_RECHARGE_BALANCE
                    needed=self.exploration_cycle.task.get('needed_energy') or self.exploration_cycle.task.get('verified_raid_cost')
                    funds_ok=((self.crystal_spending_allowed() and type(balance) is int and balance>=MIN_RECHARGE_BALANCE)
                              or (not self.crystal_spending_allowed() and type(needed) is int and type(energy) is int and energy>=needed))
                    eligible=(funds_ok or
                              (type(energy) is int and energy>=100) or (type(wings) is int and wings>=5))
                    self.recovery_streak=self.recovery_streak+1 if eligible else 0
                    if self.recovery_streak<self.cfg.get('stable_frames',2):return
                    if funds_ok:
                        self.exploration_cycle.task.update(enabled=True,phase='claim',funds_wait=False)
                        self.exploration_cycle.save();self.resume()
                    elif (type(energy) is int and energy>=100) or (type(wings) is int and wings>=5):self.resume()
                return
            if self.store.flag(self.id,'dungeon_change_pending'):
                return  # Observe every minute, but never restart the old dungeon.
            # Recovery observes real telemetry even while input remains blocked.
            # A refreshed count or energy value never authorizes an action.
            if 'energy' in o.facts:
                self.last_energy = o.facts['energy']
                self.energy_seen = time.time()
            reader = getattr(self.rec, 'read_progress', None)
            if reader:
                self.record_progress(reader(image))
            self.next_recovery_check = now + self.cfg.get('recovery_check_seconds', 60)
            if self.store.flag(self.id,'manual_pause'):
                self.recovery_streak=0
                return  # Refresh telemetry, but explicit stops forbid recovery.
            if self.reason=='Insufficient crystals' and (o.state=='charge_method' or (o.state=='shop' and 'balance' in o.facts)):
                self.block_crystal_recharge()
                # User-opened charge screens may contain restored funds.
                # Observe again before navigation; never retry an uncertain purchase.
                if not pending_purchase and not self.emergency.is_set():
                    self.recovery_streak+=1
                    if self.recovery_streak>=self.cfg['stable_frames']:self.resume()
                    return
            if self.emergency.is_set():
                self.recovery_streak=0
                return
            if self.reason=='Insufficient crystals' and o.state=='dungeon_home':
                energy=o.facts.get('energy');wings=o.facts.get('wings');red=o.facts.get('red_energy')
                eligible=(type(energy) is int and energy>=9) or (type(wings) is int and wings>=5) or (type(red) is int and red>500)
                if not eligible:
                    self.recovery_streak=0;return
            if self.reason=='unresolved_operation_after_restart' or (missing_numeric and pending_purchase):
                try:self.restore_purchase()
                except (ADBConnectionError,WindowsInputError):pass
                return
            # An exhausted reward click budget may recover only after independent
            # evidence of a different stage, never by resetting the same reward.
            if reward_stalled:
                task=self.store.flag(self.id,'tower_task') or {}
                summary_attempts=task.get('reward_attempts',{}).get('tower_summary:'+str(task.get('batch_end')),0)
                trial_recoverable=bool(o.state=='tower_summary' and o.facts.get('next_available')
                    and o.facts.get('trial_title_verified') and o.facts.get('mode') in {'normal','hard'}
                    and type(o.facts.get('cleared_floor')) is int and summary_attempts<3)
            sale_recovery=self.reason.startswith('sale_result_uncertain:') and not pending_purchase and bool(self.store.unresolved(self.id))
            from .battle_continue import verified as continue_verified,pending as continue_pending
            continue_recoverable=bool(not self.operation and not self.store.unresolved(self.id) and (
                (continue_verified(o) and not continue_pending(self) and self.reason in {
                    'dimension_screen_unverified','unknown_screen_persisted','transition_timeout',
                    'dungeon_target_unverified','activity_unknown_screen'})
                or (continue_verified(o) and o.facts.get('remember_state')=='checked' and not continue_pending(self)
                    and self.reason=='battle_continue_checkbox_unverified')
                or (self.reason=='battle_continue_unverified' and o.state in {'running','dimension_running','finished','dimension_finished'})))
            dimension_recoverable=bool(self.reason=='dimension_screen_unverified' and self.dimension_cycle.active
                and not self.operation and not self.store.unresolved(self.id)
                and (o.state in {'dimension_regions','dimension_list','dimension_preparation','dimension_running','dimension_finished','dimension_drops','dimension_drop_sets'}
                    or (o.state=='dungeon_home' and (o.facts.get('menu')=='repeat'
                        or o.facts.get('facility_button') or o.facts.get('battle_button')))
                    # 2026-11-26 account2: the '충전하시겠습니까?' prompt; the cycle answers 아니오.
                    or (self.dimension_cycle.charge_prompt(o)
                        and self.dimension_cycle.task.get('phase') in {'navigate','starting','retry'})
                    # 2026-12-02 23:15 account1: an ordinary reward left after the batch had
                    # certainly ended; the cycle settles it through its exit (shared sale engine).
                    or (o.state in {'finished','sold','sell_select','sell_confirm','sale_warning'}
                        and self.dimension_cycle.batch_over())))
            timeout_recoverable=bool(self.reason=='remote_command_timeout' and self.cfg.get('auto_initial_dragon',False)
                and not self.operation and not self.store.unresolved(self.id) and not self.remote_ticket
                and o.state=='dungeon_home' and (o.facts.get('menu')=='repeat' or o.facts.get('battle_button')
                    or o.facts.get('facility_button')))
            if not missing_numeric and not sale_recovery and not trial_recoverable and not timeout_recoverable and not dimension_recoverable and not continue_recoverable and self.reason not in {
                    'Insufficient crystals','unknown_screen_persisted','transition_timeout','loading_timeout','adb_disconnected',
                    'windows_window_missing','windows_window_minimized','windows_focus_denied',
                    'windows_focus_changed','windows_geometry_changed','windows_window_obscured',
                    'windows_user_active','windows_viewport_offscreen','dungeon_target_unverified','arena_navigation_unverified',
                    'rune_inventory_full'} and not (self.reason=='worker_error:InputUncertain'
                    # 2026-11-23 18:50 account2: one failed arena-list scroll (adb swipe) latched
                    # the account; a non-financial input recovers like an unknown screen.
                    and not self.operation and not self.store.unresolved(self.id)):
                self.recovery_streak=0
                return
            if missing_numeric:
                key = self.reason.split(': ', 1)[1]
                value = o.facts.get(key)
                dungeon_balance=(key=='balance' and 'energy' in o.facts and (o.state in {'running','finished','sold','restart'}
                    or (o.state=='shop' and str(o.facts['energy']).isdigit() and int(o.facts['energy'])>=100
                        and not self.operation and not (self.remote_ticket and self.remote_ticket['action']=='purchase'))))
                if not dungeon_balance and (value is None or not re.fullmatch(r'\d+', str(value))):
                    self.recovery_streak = 0
                    self.next_recovery_check = now + self.cfg.get('recovery_check_seconds', 60)
                    return
            safe = {'running', 'finished', 'sold', 'restart', 'sell_select', 'sell_confirm'}
            if (o.state=='dungeon_restart' and not self.operation and not self.store.unresolved(self.id)
                    and o.facts.get('dungeon') in ABYSS_DUNGEONS and preparation_verified(o.facts)
                    and str(o.facts.get('repeat')) in {'10','30'}):
                safe.add('dungeon_restart')   # 2026-11-13: x10 preparation is fixable
            if (self.reason=='arena_navigation_unverified' and self.arena_cycle.phase
                    and not self.operation and not self.store.unresolved(self.id)
                    and str(o.facts.get('arena_layout','')).startswith(('arena_home','arena_world'))):
                safe.add(o.state)
            if continue_recoverable:safe.add(o.state)
            if dimension_recoverable:safe.add(o.state)
            if self.dimension_cycle.active and not self.operation and not self.store.unresolved(self.id):
                safe.update({'dimension_regions','dimension_list','dimension_preparation','dimension_running','dimension_finished','dimension_drops','dimension_drop_sets'})
            if missing_numeric and dungeon_balance and o.state=='shop':safe.add('shop')
            if not self.operation and not self.store.unresolved(self.id):
                if self.dimension_arena.active:
                    safe.update(self.dimension_arena.RECOVERY_STATES)
                safe.update({'tower_battle','tower_result','tower_chest','tower_loot','tower_summary',
                             'tower_map','tower_modes','tower_preparation','tower_pause','tower_choice','battle_repeat_complete'})
                if o.state=='tower_defeat' and o.facts.get('failure_verified'):safe.add('tower_defeat')
                if o.state=='tower_defeat_result' and o.facts.get('defeat_verified'):safe.add('tower_defeat_result')
                safe.update({'arena_match','arena_refresh_wait','arena_no_wings','arena_match_result','arena_refresh_streak','arena_rival_result','arena_rival_not_ready','arena_rival_popup','arena_rival_confirm'})
                safe.update({'arena_choice','arena_lobby','arena_rivals','arena_preparation','arena_battle','arena_battle_off','arena_victory','arena_notice','arena_server_notice'})
            if (self.cfg.get('auto_initial_dragon',False) and not self.operation
                    and not self.store.unresolved(self.id)):
                safe.update({'dungeon_world','dungeon_list','dungeon_home','dungeon_map','dungeon_return'})
            if not self.operation and not self.store.unresolved(self.id) and not self.emergency.is_set():
                safe.add('dungeon_promotion')
                if o.state.startswith('startup_'):safe.add(o.state)
            if (o.state=='restart' and self.rec.profile.get('dungeon_navigation')
                    and (not preparation_verified(o.facts)
                         or str(o.facts.get('repeat'))!='30')):
                self.recovery_streak=0
                return
            if sale_recovery:
                safe={'running','finished','sold','restart'}
                if o.state=='sell_select' and str(o.facts.get('targets'))=='0':safe.add('sell_select')
                remaining=o.state=='sell_select' and str(o.facts.get('targets')) not in ('0','','None')
                if not remaining:
                    self._sale_remaining_since=None
                elif getattr(self,'_sale_remaining_since',None) is None:
                    self._sale_remaining_since=now
                elif (now-self._sale_remaining_since>=55 and not pending_purchase
                        and all(row[1]=='sale' for row in self.store.unresolved(self.id))
                        and time.monotonic()-getattr(self,'sale_retry_at',-1e9)>=600):
                    # 2026-11-11 QA (account2 20:33-20:39, three stops): a popup
                    # ate the confirmation and the selection stayed for minutes.
                    # A late server completion would have cleared it by now; sold
                    # runes leave the grid and cannot be sold twice. Close the
                    # record as unverified and sell the selection once more.
                    self.sale_retry_at=time.monotonic();self._sale_remaining_since=None
                    for row in self.store.unresolved(self.id):self.store.finish(row[0],'unverified')
                    self.operation=None;self.recovering_sale=False;self.expected=None
                    LOG.warning('%s sale selection unchanged for 60 s after an uncertain sale; selling it once more',self.id)
                    self.resume();return
            # A verified charge-method dialog only navigates to the shop. Never
            # recover a purchase confirmation or an uncertain purchase this way.
            if self.last_action in {'open_charge','open_remote_charge'}:
                safe.add('charge_method')
            if self.last_action=='charge_shop':
                safe.add('shop')
            if self.operation:
                safe.add('sale_warning')
            if self.reason=='rune_inventory_full':
                safe={'running'}
                if o.state=='finished' and o.facts.get('rune_full') in (True,'true','1'):
                    safe.add('finished') # New policy: settle selected rewards, then manage at home.
            if (self.reason=='arena_navigation_unverified' and o.state=='unknown'
                    and self.arena_cycle.phase=='drain' and not self.operation and not self.store.unresolved(self.id)
                    and hasattr(getattr(self.rec,'arena',None),'battle_auto_off')
                    and self.rec.arena.battle_auto_off(image)):
                # 2026-11-26 16:16-18:16 account1: a match battle with auto off but
                # without the top-right marker stayed 'unknown' for 2 h. The Arena
                # cycle enables auto from this frame once the account resumes.
                safe.add('unknown')
            signature = json.dumps([o.state, o.facts], sort_keys=True)
            self.recovery_streak = self.recovery_streak + 1 if signature == self.recovery_signature else 1
            self.recovery_signature = signature
            if o.state not in safe or self.recovery_streak < self.cfg['stable_frames']:
                if o.state not in safe:
                    self.recovery_streak = 0
                    self.next_recovery_check = now + self.cfg.get('recovery_check_seconds', 60)
                return
            if any(row[1] == 'purchase' for row in self.store.unresolved(self.id)):
                return
            LOG.info('%s normal screen verified; recovering from %s', self.id, self.reason)
            self.resume()

    def _tick(self, now=None):
        realtime = now is None
        now = time.monotonic() if now is None else now
        if getattr(self,'boot_preparing',False):
            if getattr(self,'boot_login_only',False):
                desktop=getattr(self.device,'desktop',None)
                if desktop and desktop.emergency_pressed():self.boot_login_cancel.set()
                return
            check=getattr(self.device,'check_stop',None)
            if check:check()
            return
        if self.paused.is_set() or self.emergency.is_set():
            if self.paused.is_set():
                self.check_recovery(None if realtime else now)
            if getattr(self.arena_cycle,'deferred',None):self.arena_cycle.poll_deferred()   # expiry only
            return
        idle_world=(self.world_cycle and not self.world_cycle.active and self.state.startswith('world_arena_')
                    and not self.activity.active and not getattr(self.world_cycle,'task',{}).get('start_requested'))
        if ((self.account.get('observation_only') or self.account.get('activity_mode')=='world_arena_only' or idle_world)
                and not (self.world_cycle and self.world_cycle.active)
                and hasattr(self.device,'observe_passive')):
            self.last_image=self.device.observe_passive()
        else:
            captured=time.perf_counter()
            self.last_image = (self.device.observe() if hasattr(self.device, 'observe') else self.device.capture())
            self.perf_note('capture',time.perf_counter()-captured)
        self.last_seen = time.time()
        self.last_image_seen=self.last_seen
        # 2026-12-10 design 41: where a World Arena frame's time goes before its decision (one line per 150 ticks).
        marks=[('capture',time.monotonic())]
        self._tick_marks=marks
        from .startup import preflight as startup_preflight
        if startup_preflight(self,self.last_image,time.monotonic() if realtime else now):return
        marks.append(('startup',time.monotonic()))
        from .state_reset import home_tick   # 2026-11-24: return to the main screen after a reset
        if getattr(self,'reset_home',None) and home_tick(self,self.last_image,time.monotonic()):return
        prime=getattr(self.device,'prime_capture',None)
        if prime:
            # 2026-11-11 speed: precompute the shared 1000x562 frame in the
            # prefetch thread (not for live World Arena, which reads raw frames).
            from .framecache import normalized as framecache_normalized
            self.device.frame_hook=None if (self.world_cycle and self.world_cycle.active) else framecache_normalized
        if prime and not self.account.get('observation_only') and (
                self.remote_ticket or self.expected or self.activity.active or self.exploration_cycle.active
                or getattr(getattr(self,'tower_cycle',None),'active',False)
                or self.arena_cycle.phase or (self.world_cycle and (
                    self.world_cycle.active or self.world_cycle.task.get('start_requested')))
                or self.state not in {'waiting','running','unknown'} and not idle_world):
            prime()
        from .siege_overlay import handle as handle_siege_overlay
        if handle_siege_overlay(self,self.last_image,time.monotonic() if realtime else now):return
        marks.append(('siege',time.monotonic()))
        if (self.world_cycle and self.activity.active and self.world_cycle.task.get('enabled')
                and self.world_cycle.task.get('no_more_matches')
                and callable(getattr(self.world_cycle,'retire_interrupted_match',None))
                and time.monotonic()-getattr(self,'_world_stop_checked',-1e9)>=5):
            # 2026-11-10 account2: a normal goal requested before a restart kept
            # waiting on a match cut off by the PC shutdown. account1 (18:00):
            # the match had ended but the stop was never re-evaluated, so the
            # requested arena drain never started. stop_validation disables the
            # batch only when nothing is in flight.
            self._world_stop_checked=time.monotonic()
            self.world_cycle.retire_interrupted_match()
            self.world_cycle.stop_validation()
        service = getattr(self.world_cycle,'task',{}).get('dungeon_service')
        if not service and self.world_cycle and getattr(self.world_cycle,'task',{}).get('start_requested'):
            waiting=self.world_start_wait_reason()
            if waiting:
                task=self.world_cycle.task;request=task['start_requested']
                request['at']=time.time()   # the entry deadline starts once the account is free
                if task.get('start_wait_reason')!=waiting:
                    task['start_wait_reason']=waiting;self.world_cycle.save()
                    LOG.info('%s world arena start waits: %s',self.id,waiting)
            elif self.world_cycle.process_start(self.last_image,time.monotonic() if realtime else now):return
        # 2026-12-07 14:03 account2 (user: "옥절 또 지혼자 멋대로 크리구매하고 멈췄어"): while the mailbox/daily cycle owns
        # the frames the unknown-screen timer below is never reached, so a timer started by unknown frames at 14:00:55
        # survived the whole mailbox run; the first frame after the heart purchase that fell through (the fading
        # quantity dialog) paused the account at once (unknown_screen_persisted) on the 'purchase complete' popup.
        # Crystals did not change (1053 before/after; hearts 1640 -> 140). A handled frame restarts the timer.
        if (not service and not self.world_boss.active
                and not (self.activity.active and self.activity.task.get('goal')=='world_boss')
                and self.mailbox_cycle.tick_image(self.last_image,time.monotonic() if realtime else now)):
            self.unrecognized_since=None;return
        marks.append(('mailbox',time.monotonic()))
        if (not service and not self.world_boss.active
                and not (self.activity.active and self.activity.task.get('goal')=='world_boss')
                and self.daily_cycle.tick_image(self.last_image,time.monotonic() if realtime else now)):
            self.unrecognized_since=None;return
        marks.append(('daily',time.monotonic()))
        if (not service and not self.world_boss.active
                and not (self.activity.active and self.activity.task.get('goal')=='world_boss')
                and self.village_cycle.tick_image(self.last_image,time.monotonic() if realtime else now)):
            self.unrecognized_since=None;return
        marks.append(('village',time.monotonic()))
        if not service and self.world_cycle and self.activity.active:
            if self.world_cycle.leave_for_activity(self.last_image,time.monotonic() if realtime else now):return
        if not service and self.world_cycle and self.world_cycle.active:
            self.note_stage_times(marks)
            if self.world_cycle.tick(self.last_image,time.monotonic() if realtime else now):return
        if not service and self.world_cycle:
            world=self.world_cycle.observe_preflight(self.last_image)
            if world and self.leave_finished_world_lobby(world,time.monotonic() if realtime else now):return
            if world:
                # Entering the RTA lobby must not be treated as a failed normal
                # dungeon screen, even when this account also has full controls.
                # Read-only preflight never grants permission to queue a match.
                self.state='world_arena_'+world['stage'];self.expected=None
                self.frame={'state':self.state,'facts':world,'evidence':{'world_arena_preflight':True}}
                self.observed_activity={'state':self.state,'facts':world,'updated':self.last_seen}
                if self.account.get('observation_only'):self.cache_report_image()
                return
            preparation_until=self.world_cycle.task.get('preparing_until',0)
            if self.world_cycle.task.get('preparing') and time.time()<preparation_until:
                # Keep the requested background dungeon intact while the RTA
                # adapter is being prepared. Do not launch another automatic
                # Arena/Dimension activity on this account during calibration.
                self.state='world_arena_preparing';self.expected=None
                self.frame={'state':self.state,'facts':{},'evidence':{'preparing':True}}
                self.observed_activity={'state':self.state,'facts':{},'updated':self.last_seen}
                return
            if self.world_cycle.task.get('preparing'):
                self.world_cycle.task['preparing']=False
                self.world_cycle.save()
        if self.account.get('activity_mode')=='world_arena_only':
            self.state='world_arena_waiting';self.expected=None
            self.frame={'state':self.state,'facts':{},'evidence':{'world_arena_only':True}}
            self.observed_activity={'state':self.state,'facts':{},'updated':self.last_seen}
            return
        if self.account.get('observation_only'):
            manual=self.store.flag(self.id,'world_arena_manual_validation') or {}
            from .world_arena_config import validation_accounts
            if (self.id in validation_accounts(self.cfg) and manual.get('active') and time.time()<manual.get('expires',0)):
                self.state='world_arena_manual_validation';self.expected=None
                self.frame={'state':self.state,'facts':{},'evidence':{'manual_validation':True}}
                self.observed_activity={'state':self.state,'facts':{},'updated':time.time()}
                if self.last_seen-getattr(self,'last_cached_at',0)>30:
                    self.cache_report_image();self.last_cached_at=self.last_seen
                return
            nav=self.rec.navigation.facts(self.last_image) if hasattr(self.rec,'navigation') else {}
            observed=Observation(nav.pop('state'),nav,{'observation_only':True}) if nav else self.rec.recognize(self.last_image)
            self.state=observed.state;self.expected=None
            self.frame={'state':observed.state,'facts':observed.facts,'evidence':observed.evidence}
            self.observed_activity={'state':observed.state,'facts':observed.facts,'updated':time.time()}
            if self.last_seen-getattr(self,'last_cached_at',0)>30:
                self.cache_report_image();self.last_cached_at=self.last_seen
            return
        if hasattr(self.rec,'dimension'):
            t=self.dimension_cycle.task
            # A batch stopped for a user dungeon choice is still read as dimension
            # screens until its rewards are settled.
            changing=bool((self.remote_ticket or {}).get('action','').startswith('dungeon:')
                          or (self.activity.active and self.activity.task.get('goal','').startswith('dungeon:')))
            self.rec.dimension.enabled=(self.dimension_cycle.active or changing
                                        or bool(t.get('user_stopped') and t.get('phase')=='background_for_world_arena'))
            self.rec.dimension.exiting=(self.dimension_cycle.exiting or
                (self.activity.active and self.activity.task.get('goal','').startswith('dimension:')))
        if hasattr(self.rec,'exploration'):
            self.rec.exploration.enabled=self.exploration_cycle.active
            self.rec.exploration.resource_probe=bool(self.exploration_cycle.task.get('funds_wait'))
        if hasattr(self.rec,'world_boss'):
            self.rec.world_boss.enabled=(self.world_boss.active or
                self.activity.active and self.activity.task.get('goal')=='world_boss')
        if hasattr(self.rec,'darena'):
            self.rec.darena.enabled=self.dimension_arena.active
        if hasattr(self.rec,'tower'):
            self.rec.tower.failure_enabled=bool(self.tower_cycle.active)
        if hasattr(self.rec,'tower_charge'):
            self.rec.tower_charge.enabled=self.tower_charge_authorized()
        if hasattr(self.rec,'arena'):
            self.rec.arena.notice_enabled=bool((self.arena_cycle.phase and self.arena_cycle.pending_start
                                               and not self.arena_cycle.auto_clicked and not self.arena_cycle.reward_clicked)
                                               or (self.tower_cycle.active and self.tower_cycle.task.get('inflight')))
        recognized=time.perf_counter()
        o = self.rec.recognize(self.last_image)
        self.perf_note('recognize',time.perf_counter()-recognized)
        if (self.tower_cycle.active
                and o.state in {'dungeon_energy_notice','energy_required','charge_method','shop'}
                and not self.tower_cycle.task.get('energy_detour')):
            self.tower_cycle.task['energy_detour']=True;self.tower_cycle.save()
            if o.state=='shop':return # Re-read the exact II product before planning.
        self.record_ameria_snapshot(o)
        try:self.track_energy(o)   # 2026-11-13 user: yellow energy spent/bought per day
        except Exception:LOG.exception('%s energy tracking failed',self.id)
        try:self.exploration_cycle.account_time(o)   # display telemetry only
        except Exception:LOG.exception('%s exploration timer accounting failed',self.id)
        if not service:
            self.observe_ameria(o)
        # Navigation/Arena/Dimension may return before the generic handler.
        # A recognized intervening frame ends a continuous unknown episode.
        if o.state!='unknown':self.unrecognized_since=None
        elif self.close_stray_screen():return
        if o.state=='tower_battle':
            task=self.tower_cycle.task;cleared=task.get('cleared',{}).get(task.get('verified_mode'),0)
            floor=o.facts.get('floor')
            if type(floor) is int and floor<cleared:o.facts.pop('floor',None)
            if type(task.get('current_floor')) is int and task['current_floor']<cleared:
                task['current_floor']=None;self.tower_cycle.save()
        self.state = o.state
        self.frame = {'state': o.state, 'facts': o.facts, 'evidence': o.evidence}
        self.observation_error=''
        self.observed_activity={'state':o.state,'facts':dict(o.facts),'updated':self.last_seen}
        self.observe_battle_motion(self.last_image, o.state, now)
        self.observe_navigation_result(o)
        if self.frame_stalled:
            return
        if 'energy' in o.facts:
            self.last_energy = o.facts['energy']
            self.energy_seen = time.time()
        repeat_progress=None
        if o.state in {'running','finished','sold','dungeon_home'}:
            observed_reader=getattr(self.rec,'read_observed_progress',None)
            if observed_reader:
                repeat_progress=observed_reader(self.last_image,o.state,allow_building=not (
                    self.remote_ticket or self.expected or self.activity.active
                    or self.exploration_cycle.active or self.arena_cycle.phase))
            else:
                reader=getattr(self.rec,'read_progress',None)
                if reader:repeat_progress=reader(self.last_image)
        if repeat_progress:
            self.record_progress(repeat_progress)
        if (o.state in {'finished','sold'} and self.channel_repeat_charge(o)
                and ((repeat_progress and repeat_progress.get('count')==repeat_progress.get('total')==30)
                     or o.evidence.get('finish_complete',0)>=.99)):
            self.set_channel_repeat_batch()
        stable_facts=dict(o.facts)
        if o.state.startswith('tower_'):stable_facts.pop('repeat_complete_xy',None)
        if o.state in {'tower_result','tower_chest'}:
            stable_facts.pop('result_verified',None);stable_facts.pop('energy_shortage',None)
        signature = json.dumps([o.state, stable_facts], sort_keys=True)
        if signature != self.logged_signature:
            LOG.info('%s observed=%s facts=%s evidence=%s', self.id, o.state, o.facts, o.evidence)
            self.logged_signature = signature
        if self.watch_crystals(o):return
        self.streak = self.streak + 1 if signature == self.last_signature else 1
        self.last_signature = signature
        # 2026-12-09 design 36: another game account logged in on this slot (village nickname) -> switch records.
        from .game_identity import watch as identity_watch
        if identity_watch(self,o,now):return
        from . import rune_inventory
        rune_inventory.observe(self,o,now)
        rune_hold=rune_inventory.active(self)
        actual_dungeon=o.facts.get('dungeon')
        actual_verified=(actual_dungeon=='raid' and o.facts.get('difficulty')=='5' or
                         actual_dungeon in ABYSS_DUNGEONS and preparation_verified(o.facts))
        if o.state=='running' and o.facts.get('battle_supported') is not False:
            self.repeat_running_at=time.monotonic()   # 2026-12-18: see the idle dungeon entry below
        if (self.streak>=2 and o.state=='running' and actual_verified
                and o.facts.get('battle_supported') is True and not self.remote_ticket
                and not self.activity.active and not self.operation
                and not self.store.flag(self.id,'dungeon_change_pending')):
            self.store.flag(self.id,'dungeon',actual_dungeon)
        self.tower_cycle.reconcile(o,now)
        if o.state=='tower_defeat' and o.facts.get('failure_verified') and self.tower_cycle.active:
            if self.tower_cycle.tick(o,now):return
        if o.state in {'macro_test','macro_test_suspected','crystal_shortage','battle_failed','tower_defeat','rune_inventory_full'}:
            self.pause('tower_battle_failed' if o.state=='tower_defeat' else o.state);return
        from .startup import handle as handle_startup
        if handle_startup(self,o,now):return
        if o.state=='dungeon_promotion':
            if self.operation or self.store.unresolved(self.id):
                self.pause('promotion_during_unresolved_operation')
                return
            if self.promotion_since is None:self.promotion_since=now
            if self.cfg['mode']=='observe':return
            if not o.facts.get('close_verified'):return
            paired=self.cfg.get('paired_frame_confirmation',False) and self.cfg['stable_frames']==2
            if self.streak<self.cfg['stable_frames'] and not paired:return
            self.promotion_attempts=[stamp for stamp in self.promotion_attempts if now-stamp<60]
            if len(self.promotion_attempts)>=3:
                self.pause('promotion_close_failed')
                return
            if self.promotion_attempts and now-self.promotion_attempts[-1]<10:return
            if self.cfg['mode']=='dry_run':return
            fresh_image=self.device.capture()
            fresh=self.rec.recognize(fresh_image)
            self.last_image=fresh_image
            if fresh.state!=o.state or fresh.facts!=o.facts:return
            point=fresh.facts.get('close_xy')
            xy=tuple(round(v*fresh_image.size[i]/(1000,562)[i]) for i,v in enumerate(point)) if point else action_coordinates(self.rec.profile,'close_promotion',fresh_image.size,self.cfg.get('tap_offset_pixels',0))
            # Closing an identified offer cannot replace the audit/transition
            # state of a purchase, sale, or dungeon change.
            self.tower_cycle.normal_completion_offer(fresh)
            self.device.tap(xy)
            self.promotion_attempts.append(now)
            self.history.append((time.time(),'close_promotion'))
            LOG.info('%s action=close_promotion; retaining transition',self.id)
            self.streak=0
            return
        self.arena_cycle.record_wings(o.facts)
        choice=(self.store.flag(self.id,'user_dungeon_priority') or {}) if o.state in {'finished','sold'} else {}
        if (choice and o.facts.get('dungeon')==choice.get('target')
                and (o.evidence.get('finish_complete',0) or 0)>=.98):
            self.store.flag(self.id,'user_dungeon_priority',{})   # the chosen batch is done
        if (o.facts.get('battle_supported') is False and not self.remote_ticket
                and not self.activity.active and not self.operation and not self.store.unresolved(self.id)):
            # Observe a separately selected battle without applying Dragon's
            # recharge, rune sale or restart policy to it.
            if o.state in {'finished','sold'}:self.pause('external_battle_complete')
            return
        from .battle_continue import handle as handle_battle_continue
        if handle_battle_continue(self,o,now):return
        self.retire_recovered_sale(o)
        from .morning_routine import tick as morning_tick
        if not rune_hold and morning_tick(self,o,now,repeat_progress=repeat_progress):return
        from . import blessing_mode
        if blessing_mode.managed(self) and blessing_mode.task(self).get('phase')=='settling' and self.activity.active:
            if self.activity.tick(o,now):return
        # 2026-12-06 12:31 희옥 (also 12-02 22:02): the Inferas window was folded for the 10-minute
        # village check; an Arena request held the village, so the idle dungeon return created
        # an 'initial' ticket and tapped open_repeat. That reopened the RUNNING Inferas batch, the
        # cycle kept the screen and the ticket expired 5 min later (remote_command_timeout, 1h40m
        # stop). The batch is the account's activity: drop the local idle ticket (it is not a
        # user command) instead of letting it time out. All accounts.
        if (self.remote_ticket and self.remote_ticket.get('initial') and o.state.startswith('dimension_')
                and self.dimension_cycle.active and not self.dimension_cycle.exiting
                and not self.operation and not self.store.unresolved(self.id)):
            LOG.info('%s Inferas batch owns the screen (%s); idle dungeon return cancelled',self.id,o.state)
            self.finish_remote('cancelled','인페라스 진행 중 · 던전 자동 복귀 취소')
            self.expected=None
        # Automatic activity handlers can return before the generic deadline
        # check. Preserve the existing ticket deadline, never renew it here.
        if (self.remote_ticket and now>=self.remote_ticket['expires']
                and not self.operation and not self.store.unresolved(self.id)):
            self.pause('remote_command_timeout')
            return
        if self.arena_cycle.deferred and not self.world_boss.active:self.arena_cycle.poll_deferred(o)
        if self.world_boss.active and self.world_boss.tick(o,now):return
        if self.world_boss.maybe_auto(o,now):return
        if not service and self.adopt_running_dungeon(o,now,repeat_progress=repeat_progress):return
        if service:
            if self.rta_dungeon_service_holds(service, o, now):
                return
        elif self.activity.active and self.activity.task.get('goal') in {'world_boss','rune_inventory_manage'}:
            # Explicit Boss navigation must not be swallowed by automatic Arena,
            # Inferas or exploration probes. False yields only to audited settlement.
            if self.activity.tick(o,now,repeat_progress=repeat_progress):return
        elif self.tower_charge_authorized() and o.state in {'energy_required','charge_method','shop','purchase_confirm','purchase_done'}:
            # The verified Trial shortage owns this recharge. Background
            # Inferas/exploration may not consume its shop or timeout budget.
            pass
        elif (self.tower_cycle.active and (
              (self.tower_cycle.task.get('service') or self.tower_cycle.task.get('entry_pending')) and o.state in
              {'running','finished','sold','restart','dungeon_restart','battle_continue_confirm',
               'sell_select','sell_confirm','sale_warning','energy_required','charge_method','shop','purchase_confirm','purchase_done'}
              or self.tower_cycle.task.get('entry_pending') and o.state in
              {'dungeon_home','dungeon_map','dungeon_world','dungeon_list','dungeon_return'})):
            # The Trial's background result belongs to the audited ordinary
            # sale/restart engine, not to the separate folded Inferas cycle.
            if self.tower_cycle.tick(o,now):return
        elif self.activity.active and self.activity.task.get('goal','').startswith('tower:'):
            if self.activity.tick(o,now,repeat_progress=repeat_progress):return
        else:
            # Observed Trial screens own the foreground even while Inferas
            # continues behind them. Its background controller must not eat rewards.
            if ((o.state.startswith('tower_') or
                 self.tower_cycle.task.get('background_dimension') and o.state in
                 {'dimension_running','dungeon_home','dungeon_map','dungeon_world','dungeon_list','tower_choice','unknown','loading','dungeon_energy_notice'}
                 or self.tower_cycle.task.get('inflight') and o.state in {'unknown','loading'})
                    and self.tower_cycle.active
                    and not self.operation and not self.store.unresolved(self.id)
                    and not self.activity.active and self.tower_cycle.tick(o,now)):
                # Loading/effects belong to the foreground Trial too. Inferas
                # cannot accumulate an unknown-screen timeout while folded.
                if self.dimension_cycle.task.pop('unknown_since',None) is not None:
                    self.dimension_cycle.save()
                # A folded exploration is also suspended by the foreground
                # Trial. Its old wall-clock timeout must not expire on effects.
                if self.exploration_cycle.task.pop('unknown_since',None) is not None:
                    self.exploration_cycle.save()
                return
            if self.dimension_arena.tick(o,now):return   # 2026-11-13 차원 아레나 (explicit request only)
            if self.exploration_cycle.tick(o,now):return
            if self.recover_sale_home(o,now):return
            # User 2026-11-18: waiting at home after a COMPLETED Ameria blessing is
            # ordinary management; 100+ red energy starts the Ancient (Inferas) batch.
            # Only an Ameria batch that is still consuming keeps the account.
            if not rune_hold and not blessing_mode.consuming(self) and self.dimension_cycle.consider_auto(o,now):return
            if o.state!='dungeon_promotion' and self.activity.tick(o,now,repeat_progress=repeat_progress):return
            if (not rune_hold or self.dimension_cycle.exiting) and (not blessing_mode.consuming(self) or self.dimension_cycle.exiting) and o.state!='dungeon_promotion' and self.dimension_cycle.tick(o,now):return
            if o.state.startswith('dimension_') and not (o.state=='dimension_running' and self.remote_ticket
                                                          and self.remote_ticket['action'].startswith('dungeon:')):return
            if not self.dimension_cycle.exiting and o.state!='dungeon_promotion' and self.tower_cycle.tick(o,now):return
            if o.state.startswith('tower_') or o.state=='battle_repeat_complete':
                return # Await stable Trial adoption; dungeon recovery cannot handle it.
            if not self.dimension_cycle.exiting and (not self.tower_cycle.active or self.tower_cycle.task.get('suspended_by')=='arena') and not self.activity.active and self.arena_cycle.tick(o,now):return
        if (o.state in {'dungeon_home','dungeon_map','dungeon_return','dungeon_world','dungeon_list'}
                and not self.remote_ticket
                and (self.operation or self.store.unresolved(self.id) or self.store.flag(self.id,'dungeon_change_pending'))):
            return
        if rune_hold and o.state=='dungeon_home' and not self.remote_ticket and not self.activity.active:return
        if (not rune_hold and self.cfg.get('auto_initial_dragon',False) and self.cfg['mode']=='live' and o.state in {'dungeon_world','dungeon_list','dungeon_home','dungeon_map','dungeon_return'}
                and not self.remote_ticket and not self.operation and not self.store.unresolved(self.id)
                and not self.store.flag(self.id,'dungeon_change_pending')
                and now>=self.initial_entry_failed_until and self.streak>=self.cfg['stable_frames']
                and time.monotonic()-getattr(self,'repeat_running_at',-1e9)>=self.REPEAT_RUNNING_HOLD):
            # 2026-12-18 08:48 옥절: 08:46:40 its 30-run repeat battle was verified running; after the village shop the
            # portal was not found, so this idle entry took the world-map route into Cairos and the game refused it
            # ('연속전투 진행 중에는 …') -> unknown -> paused. A batch seen running in the last 15 minutes is the
            # account's dungeon: no idle entry until then (the hourly/arena checks still open it). All accounts.
            # Only verified idle navigation screens can initiate the default.
            # Existing battles and explicit account-local changes retain priority.
            # This is local idle recovery, not a durable user dungeon command.
            # A transient recognition failure must not leave the account stuck
            # behind dungeon_change_pending or require another remote request.
            self.rec.validate_live(self.account.get('sale_conditions_confirmed'),False)
            for name in ('open_repeat','select_battle_facility','open_active_battle',
                         'return_home_map','close_magic_shop','cancel_preparation','close_map_list',
                         'open_cairos','choose_dragon','choose_hard','set_repeat_30','start'):
                action_coordinates(self.rec.profile,name,self.rec.profile['size'])
            saved_target=self.store.flag(self.id,'dungeon')
            target=(blessing_mode.task(self).get('target') if blessing_mode.consuming(self) else
                    saved_target if saved_target in SUPPORTED_DUNGEONS else home_dungeon(self))
            self.remote_ticket={'id':'initial-'+self.id,'action':'dungeon:'+target,'initial':True,
                                'callback':lambda *args:None,'phase':'requested',
                                'expires':(time.monotonic() if realtime else now)+300}
            self.expected=None
            self.initial_entry_failed_until=now+30
            LOG.info('%s initial dungeon entry requested: %s',self.id,target)
            return
        if (self.cfg.get('auto_initial_dragon',False) and not self.remote_ticket
                and o.state in {'dungeon_home','dungeon_map','dungeon_return','dungeon_world','dungeon_list'}):
            return  # Wait for two idle observations even with paired click confirmation.
        if self.promotion_since is not None:
            if self.expected:self.deadline+=max(0,now-self.promotion_since)
            self.promotion_since=None
            self.promotion_attempts=[]
        if (o.state=='dungeon_return' and self.remote_ticket
                and self.remote_ticket['action'].startswith('dungeon:')
                and not self.operation and not self.store.unresolved(self.id)):
            self.expected=None  # A verified back route can repair a wrong preparation screen.
        if (self.crystal_blocked and o.state=='shop' and 'balance' in o.facts
                and self.integer(o.facts,'balance')>=self.recharge_floor() and self.streak>=self.cfg['stable_frames']):
            self.confirm_crystal_balance(o.facts)
        if o.state in {'macro_test', 'crystal_shortage', 'battle_failed'}:
            self.pause(o.state)
            return
        # A server response can briefly expose the fully recognized shop
        # between confirmation and the completion dialog. Observe only: no
        # repeat confirmation, no close, and no balance-delta inference.
        if (self.operation and self.last_action == 'confirm_purchase'
                and o.state in {'shop', 'unknown'} and self.purchase_confirmation_at is not None
                and 0 <= now - self.purchase_confirmation_at < 2):
            return
        if (self.operation and self.last_action == 'confirm_purchase'
                and o.state not in {'purchase_done', 'purchase_confirm', 'loading'}):
            # A challenge may leave the shop header visible. Do not wait for
            # a transition timeout or send any further input on this account.
            self.pause('macro_test_suspected')
            return
        if o.state == 'unknown':
            if self.unrecognized_since is None:
                self.unrecognized_since = now
            # 2026-11-11 QA: a battle scene or a blank loading frame is not a
            # screen to act on; observe longer (still no input) before pausing.
            from .screen_hold import grace, battle_view
            profile_dir = getattr(getattr(self.rec, 'path', None), 'parent', None)
            limit = (grace(self.last_image, profile_dir, self.cfg['unknown_grace'])
                     if profile_dir is not None else self.cfg['unknown_grace'])
            if (self.expected and 'running' in self.expected and self.last_action in {'start','confirm_start'}
                    and limit > self.cfg['unknown_grace'] and battle_view(self.last_image, profile_dir)):
                LOG.info('%s battle scene after start: battle running, waiting without input', self.id)
                self.expected = None
            if now - self.unrecognized_since >= limit:
                self.pause('unknown_screen_persisted')
            if self.expected and now >= self.deadline:
                self.pause('transition_timeout')
            return
        self.unrecognized_since = None
        if (o.state == 'loading' or (o.state=='restart' and self.rec.profile.get('dungeon_navigation')
                                    and not preparation_verified(o.facts))):
            if self.loading_since is None:
                self.loading_since = now
            if now - self.loading_since > self.cfg['loading_grace'] or (self.expected and now >= self.deadline):
                self.pause('dungeon_target_unverified' if o.state=='restart' else 'loading_timeout')
            return
        self.loading_since = None
        if o.state in {'shop', 'purchase_confirm'} and self.expected != {'shop_after_purchase'}:
            required = ('energy', 'balance') if o.state == 'shop' else ('energy',)
            if (o.state=='shop' and str(o.facts.get('energy','')).isdigit() and int(o.facts['energy'])>=100
                    and not self.operation and not (self.remote_ticket and self.remote_ticket['action']=='purchase')):
                required=('energy',)
            missing = [key for key in required if key not in o.facts]
            # Animation can briefly hide telemetry. Re-read without closing
            # and reopening the shop, and never buy from an incomplete frame.
            if missing:
                if self.numeric_wait_since is None: self.numeric_wait_since = now
                if now - self.numeric_wait_since >= self.cfg.get('numeric_read_grace', 15):
                    self.pause('Missing numeric evidence: ' + missing[0])
                return
        self.numeric_wait_since = None
        if self.remote_ticket and now >= self.remote_ticket['expires']:
            self.pause('remote_command_timeout')
            return
        if self.expected and now >= self.deadline:
            self.pause('transition_timeout')
            return
        # For the two-frame policy, the mandatory fresh pre-click capture
        # can serve as the second matching frame instead of a third scan.
        paired_confirmation = (self.cfg.get('paired_frame_confirmation', False)
                               and self.cfg['stable_frames'] == 2
                               and self.cfg['mode'] == 'live')
        if self.streak < self.cfg['stable_frames'] and not paired_confirmation:
            return
        # Observation mode never executes or creates purchase/sale records.
        if self.cfg['mode'] == 'observe':
            return
        # Context-specific branches share screen rules, not fabricated screen states.
        contextual = None
        if self.remote_ticket and o.state=='running' and self.remote_ticket['phase']=='bought':
            self.finish_remote('succeeded',self.name+': 번개 300개 구매 확인 (90 크리스탈) · 던전 플레이 중')
        elif self.remote_ticket and self.remote_ticket['action']=='restart' and o.state=='running':
            self.finish_remote('succeeded',self.name+': 던전 재시작 확인')
        if (self.remote_ticket and self.remote_ticket['action']=='purchase' and
                self.remote_ticket['phase']=='requested' and o.state in {'running','finished','sold','restart'}):
            contextual=('open_remote_charge',{'energy_required','charge_method','shop'})
        verifying_sale = self.operation and (self.last_action in {'confirm_sell', 'confirm_sale_warning'} or self.recovering_sale or
                                             self.expected == {'verify_sale_selection'})
        if contextual:
            pass
        elif verifying_sale and o.state in {'finished', 'sold', 'dimension_finished'}:
            # 2026-12-12 13:44 옥절 (user "룬정리해도 계속 저러네"): a rune-full Inferas result sold its runes and
            # the result came back read as dimension_finished (the red-energy result of the same window), not
            # finished/sold. The sale waited for 'sold' -> transition_timeout and 'sale to confirm' for 3 h.
            # It is the same reward grid with the same selection button: verify the empty selection.
            # Opening selection is a toggle. Wait for its actual screen ACK;
            # another tap during the entrance animation can close it again.
            if self.expected == {'verify_sale_selection'} and self.last_action == 'open_sell':
                return
            # SOLD stamps shrink when the reward grid grows. Verify that the
            # original selection is empty instead of repeating the sale.
            contextual = ('open_sell', {'verify_sale_selection'})
        elif verifying_sale and o.state == 'sell_select':
            if self.integer(o.facts, 'targets') != 0:
                if self.sale_confirmation_at is not None and now-self.sale_confirmation_at<self.cfg.get('sale_result_grace',2):
                    return  # Server can briefly retain the old selection after confirmation.
                self.pause('sale_result_uncertain: 판매 대상이 남아 있습니다')
                return
            self.store.finish(self.operation, 'confirmed')
            self.operation = None
            self.recovering_sale = False
            # The empty selection settled this sale. A changed fresh frame
            # may reject Cancel, but cannot leave a synthetic ACK outstanding
            # after its operation was already completed.
            self.expected = None
            contextual = ('cancel_sell', {'finished_no_sale'})
        elif (verifying_sale and o.state == 'running' and self.expected == {'sold', 'sale_warning'}
                and self.last_action == 'confirm_sell' and self.sale_confirmation_at is not None
                and now - self.sale_confirmation_at >= self.cfg.get('sale_result_grace', 2)):
            # 2026-11-11 23:51 account3: the selection was sold from the running
            # repeat window, which then shows the running battle again (no SOLD
            # result frame). Keep the sale as unverified in the audit trail and
            # continue; it is never re-confirmed.
            self.store.finish(self.operation, 'unverified')
            self.operation = None
            self.recovering_sale = False
            self.expected = None
            LOG.info('%s sale from the running repeat window; result kept as unverified', self.id)
        elif self.recovering_sale and o.state in {'running', 'restart'}:
            # A new battle has already begun; keep the unverified sale in the
            # audit trail, but never resend its confirmation or block gameplay.
            self.store.finish(self.operation, 'unverified')
            self.operation = None
            self.recovering_sale = False
            self.expected = None
        elif self.expected == {'finished_no_sale'} and o.state in {'finished', 'sold'}:
            # User 2026-11-11 (later): a repeat ended by defeat ("전투 패배로 연속
            # 전투가 종료") is retried in the same dungeon unless a dungeon change
            # was requested. It follows exactly the normal finished path below.
            defeated = o.facts.get('repeat_defeated') in (True, 'true', '1')
            if defeated:
                LOG.info('%s repeat battle ended by defeat; %s', self.id,
                         'following the requested dungeon change'
                         if self.remote_ticket and self.remote_ticket['action'].startswith('dungeon:')
                         else 'retrying the same dungeon')
            if service:
                target = o.facts.get('dungeon')
                energy = str(o.facts.get('energy', ''))
                if (target in SUPPORTED_DUNGEONS and o.facts.get('battle_supported') is True
                        and energy.isdecimal() and int(energy) >= 50
                        and (not o.facts.get('energy_shortage') or service.get('charged'))
                        and not (target=='dragon' and o.facts.get('ameria_remaining')==0
                                 and self.account.get('ameria_run_day')
                                 and self.ameria_standard_dungeon_day!=self.account.get('ameria_run_day'))):
                    service['target'] = target
                    contextual = ('restart', {'restart','dungeon_restart'})
                elif (target in SUPPORTED_DUNGEONS and o.facts.get('battle_supported') is True
                        and service.get('phase') != 'charging' and not service.get('charged')
                        and energy.isdecimal() and int(energy) < 100
                        and self.account.get('recharge', {}).get('enabled') and not self.crystal_blocked):
                    # User policy (2026-11-08): a completed dungeon found from the
                    # RTA lobby buys 300 energy only when short, then restarts.
                    # The purchase keeps every existing check (III/300/90, floor).
                    try:
                        contextual = self.plan(o)
                    except ValueError as exc:
                        LOG.warning('%s world_arena dungeon recharge skipped: %s', self.id, exc)
                        contextual = ('close_repeat_world', None)
                    if contextual and contextual[0] == 'open_charge':
                        service.update(phase='charging', at=time.time(), target=target)
                        self.world_cycle.save()
                        LOG.info('%s world_arena dungeon energy %s; buying 300 before restart', self.id, energy)
                    else:
                        contextual = ('close_repeat_world', None)
                else:
                    contextual = ('close_repeat_world', None)
            elif defeated and self.remote_ticket and self.remote_ticket['action'].startswith('dungeon:'):
                contextual = None   # an explicit dungeon change request navigates away below
            elif ((self.ameria_authorized() or self.channel_repeat_charge(o) or (self.account.get('recharge', {}).get('enabled') and not self.crystal_blocked))
                    and 'energy' in o.facts and self.integer(o.facts, 'energy') < 100):
                contextual = self.plan(o)
            elif self.hold_blocks_restart(o):
                # User 2026-11-11: runes were sold; below the resume level the
                # repeat window is closed and the account waits at home.
                self.arena_cycle.mark_hold_settled()
                contextual = ('close_repeat_world', None)
            else:
                # 2026-11-13: with the '30회 연속 전투' box cleared by the game the
                # preparation is read as dungeon_restart (x10); accept it here.
                contextual = ('restart', {'restart','dungeon_restart'})
        elif self.expected == {'shop_after_purchase'} and o.state == 'shop':
            contextual = ('close_shop', self.charge_return_states())
        elif self.expected:
            # The repeat window of an Inferas batch is the same battle window:
            # opening it shows dimension_running / dimension_finished (2026-11-10
            # 23:40 account3: open_repeat waited for 'running' and timed out).
            alias={'dimension_running':'running','dimension_finished':'finished'}.get(o.state)
            # 2026-12-12 옥절: after the empty-selection check on an Inferas result, Cancel returns to that same
            # dimension_finished result (the 'finished_no_sale' ACK); it timed out the same way as the sale did.
            settled=o.state=='dimension_finished' and 'finished_no_sale' in self.expected
            if o.state not in self.expected and alias not in self.expected and not settled:
                if now >= self.deadline:
                    self.pause('transition_timeout')
                return
            self.expected = None
            if settled:
                return  # the Inferas owner takes its result screen back on the next frame
        if not verifying_sale and not self.dimension_cycle.exiting:
            from .dungeons import transition
            changing_action=transition(self,o,repeat_progress=repeat_progress)
            if changing_action:
                if changing_action[0]=='wait':return
                contextual=changing_action
        if service and contextual is None and o.state in {'finished','sold'}:
            contextual = ('open_sell', {'sell_select'})
        if service and contextual is None and o.state in {'restart','dungeon_restart'}:
            if (o.facts.get('dungeon') != service.get('target') or not preparation_verified(o.facts)
                    or str(o.facts.get('repeat'))!='30'):
                self.pause('world_arena_dungeon_service_unverified')
                return
            contextual = ('raid_start' if service['target']=='raid' else 'start', {'running','battle_continue_confirm','dungeon_energy_notice','charge_method'})
        action = contextual or self.plan(o)
        if not action:
            return
        name, following = action
        # 2026-11-11 account1: an activity closed the repeat window, then the
        # still-fading 'sold' frame planned open_sell; that tap hit the village
        # "정보" button. No result-window input right after a close tap.
        if (o.state in {'finished','sold'} and name!='close_repeat_world'
                and time.monotonic()-getattr(self,'repeat_closed_at',-1e9)<self.REPEAT_CLOSE_GRACE):
            return
        from .kairos_extra import route_point, scroll_ready, record_scroll
        point=route_point(name,o.facts)
        xy=(tuple(round(point[i]*self.last_image.size[i]/(1000,562)[i]) for i in range(2))
            if point else action_coordinates(self.rec.profile,name,self.last_image.size))
        if name in {'open_active_battle','select_battle_facility'}:
            xy=tuple(round(v*self.last_image.size[i]/(1000,562)[i]) for i,v in enumerate(o.facts['battle_button' if name=='open_active_battle' else 'facility_button']))
        if self.cfg['mode'] == 'dry_run':
            if self.planned_signature != signature:
                LOG.info('%s DRY RUN: %s at %s evidence=%s', self.id, name, xy, o.evidence)
                self.planned_signature = signature
            return
        if not scroll_ready(self,name,o,now):return
        from .raid import input_ready as raid_input_ready, record_input as record_raid_input
        if not raid_input_ready(self,name,o,now):return
        # Fresh screenshot immediately before any input.
        fresh_image = self.device.capture()
        idle_navigation=(name=='select_battle_facility' and o.state=='dungeon_home'
                         and o.facts.get('menu')=='basic' and o.facts.get('idle_facility_verified')
                         and hasattr(self.rec,'arena') and hasattr(self.rec,'navigation'))
        repeat_navigation=(name=='select_battle_facility' and o.state=='dungeon_home'
                           and o.facts.get('menu')=='basic' and not idle_navigation
                           and bool(o.facts.get('facility_button'))
                           and hasattr(self.rec,'arena') and hasattr(self.rec,'navigation'))
        if (name=='open_repeat' and o.state=='dungeon_home' and o.facts.get('menu')=='repeat'
                and hasattr(self.rec,'arena') and hasattr(self.rec,'navigation')):
            if self.rec.navigation.facts(fresh_image,promotion_only=True):return
            route=self.rec.arena.facts(fresh_image,navigation_only=True)
            if not route.get('state','').startswith('arena_home_repeat'):return
            fresh=Observation('dungeon_home',{'menu':'repeat'},{'home_route_verified':True})
        elif idle_navigation or repeat_navigation:
            from PIL import Image
            # Recheck this navigation target, not unrelated OCR and timers.
            # Starts, purchases and sales retain full fresh recognition.
            if self.rec.navigation.facts(fresh_image,promotion_only=True):return
            route=self.rec.arena.facts(fresh_image,navigation_only=True)
            before=o.facts.get('facility_button')
            from .framecache import normalized as framecache_normalized
            normalized=framecache_normalized(fresh_image)
            complete_kind=None
            if repeat_navigation:
                for kind,flag in (('repeat','dungeon_complete'),('exploration','exploration_complete')):
                    complete=o.facts.get(flag+'_xy')
                    if (o.facts.get(flag) is True and isinstance(complete,(list,tuple))
                            and len(complete)==2 and before
                            and max(abs(a-b) for a,b in zip(complete,before))<=3):
                        complete_kind=kind
                        break
            if idle_navigation:
                point=self.rec.arena.locate_idle_facility(normalized,near=before)
            elif complete_kind:
                # COMPLETE text and its badge have a different centre from a
                # running marker. Preserve repeat versus exploration identity.
                point=self.rec.arena.locate_complete(normalized,near=before,kind=complete_kind)
            else:
                point=self.rec.arena.locate_facility(normalized,near=before)
            tolerance=3 if idle_navigation else 8
            if (repeat_navigation and not complete_kind and before
                    and (not point or max(abs(a-b) for a,b in zip(point,before))>tolerance)):
                # 2026-12-13 14:08/14:31/15:02 칸다소바 (user "칸다소바는 왜 또 멈췄니"; also 12-10 392x, 12-11 226x):
                # the village read found the portal by its body templates (no arena marker on an idle portal), but
                # this pre-tap recheck only tried the marker locator, which returns None there. Every tap was
                # refused for 5 min and the game-start death30 ticket ended remote_command_timeout. The 12-09 19:43
                # 훈익 fix (arena.py, same body proof) had not reached this dungeon path. All accounts.
                for locate in (lambda:self.rec.navigation.locate_facility_body(normalized,before),
                               lambda:self.rec.arena.locate_exact_body(normalized)):
                    body=locate()
                    if (isinstance(body,(list,tuple)) and len(body)==2
                            and max(abs(a-b) for a,b in zip(body,before))<=tolerance):
                        point=list(body);break
            displacement=max(abs(a-b) for a,b in zip(point,before)) if point and before else None
            if (route.get('state')!='arena_home_basic' or not before or not point
                    or displacement>tolerance):
                reason=('menu_mismatch' if route.get('state')!='arena_home_basic' else
                        'point_missing' if not before or not point else 'point_displaced')
                LOG.info('%s facility fresh rejected=%s route=%s before=%s point=%s displacement=%s',
                         self.id,reason,route.get('state'),before,point,displacement)
                return
            # Recheck the same marker/body locator used to plan this route.
            # Different accepted facility templates have different centres;
            # a body-only check must not replace an already verified marker.
            fresh=Observation(o.state,dict(o.facts,facility_button=point),
                              {'idle_facility_fresh' if idle_navigation else 'repeat_facility_fresh':True})
        else:fresh = self.rec.recognize(fresh_image)
        self.last_image = fresh_image
        changed=fresh.state!=o.state or fresh.facts!=o.facts
        if name in {'open_repeat','select_battle_facility','open_active_battle'} and fresh.state==o.state=='dungeon_home':
            changed=fresh.facts.get('menu')!=o.facts.get('menu')
            if name!='open_repeat':
                key='battle_button' if name=='open_active_battle' else 'facility_button'
                before,after=o.facts.get(key),fresh.facts.get(key)
                tolerance=8 if repeat_navigation else 3
                changed=changed or not before or not after or max(abs(before[i]-after[i]) for i in range(2))>tolerance
        if changed:
            if fresh.state in {'macro_test', 'crystal_shortage', 'battle_failed'}:
                self.pause(fresh.state)
            else:
                self.streak = 0
                self.last_signature = None
                LOG.info('%s screen changed; rechecking without input', self.id)
            return
        if not self.navigation_input_allowed(name, fresh):
            return
        if fresh.state=='shop' and 'balance' in fresh.facts and not self.operation:
            self.confirm_crystal_balance(fresh.facts)
        # Resolution may have changed between the two captures.
        point=route_point(name,fresh.facts)
        xy=(tuple(round(point[i]*fresh_image.size[i]/(1000,562)[i])+self.cfg.get('tap_offset_pixels',0) for i in range(2))
            if point else action_coordinates(self.rec.profile,name,fresh_image.size,self.cfg.get('tap_offset_pixels',0)))
        if name=='select_product' and self.tower_charge_authorized():
            point=fresh.facts.get('product_xy')
            if not point:return
            xy=tuple(round(point[i]*fresh_image.size[i]/(1000,562)[i]) for i in range(2))
        if name in {'open_active_battle','select_battle_facility'}:
            xy=tuple(round(v*fresh_image.size[i]/(1000,562)[i])+self.cfg.get('tap_offset_pixels',0) for i,v in enumerate(fresh.facts['battle_button' if name=='open_active_battle' else 'facility_button']))
        with self.control:
            if self.paused.is_set() or self.emergency.is_set() or self.stop.is_set():
                return
            if name == 'confirm_purchase':
                c = self.account['recharge']
                n,used=self.store.usage(self.id,self.period())
                remote=self.remote_ticket and self.remote_ticket['action']=='purchase' and self.remote_ticket['phase'] in {'requested','opening'}
                remote = remote or self.ameria_authorized() or self.tower_charge_authorized()
                self.check_charge(fresh.facts, verify_balance=False)
                price=60 if self.tower_charge_authorized() else 90
                if price==60 and not self.crystal_spending_allowed():
                    from . import crystal_policy
                    crystal_policy.note_tower_purchase(self.store,self.id)   # counted before the YES input
                self.operation = self.store.begin(self.id, 'purchase', self.period(), price,
                                                   n+1 if remote or c.get('max_count') is None else c['max_count'],
                                                   used+price if remote or c.get('max_crystals') is None else c['max_crystals'])
                self.store.purchase_context(self.operation, self.baseline)
            elif name == 'confirm_sell':
                self.operation = self.store.begin(self.id, 'sale', self.period())
            if name == 'close_purchase':
                if self.operation:
                    self.store.finish(self.operation, 'confirmed')
                self.operation = None
                self.recharge_confirmed = True
                if self.remote_ticket and self.remote_ticket['action']=='purchase':
                    self.finish_remote('succeeded',self.name+': 번개 300개 충전 완료 · 구매 완료 화면 확인. 던전 종료 후 룬 선택판매·재시작을 이어갑니다.')
            if name=='close_shop' and getattr(self,'tower_shop_unbought',False):
                # 2026-12-15 23:2x: a Trial shortage that cannot be charged (crystals below 60, the daily limit, or
                # the setting off) restarted the batch every 4 s (energy notice -> shop -> close -> start).
                self.tower_shop_unbought=False
                tower_cycle=getattr(self,'tower_cycle',None)
                if tower_cycle is not None and tower_cycle.active and tower_cycle.task.get('energy_detour'):
                    tower_cycle.wait_for_energy()
            self.last_action = name
            if name == 'confirm_purchase':
                self.purchase_confirmation_at = time.monotonic() if realtime else now
            if name in {'confirm_sell','confirm_sale_warning'}:
                self.sale_confirmation_at=time.monotonic() if realtime else now
            if name=='check_sale_warning_dont_show':
                self.sale_dont_show_tap=(self.operation,time.monotonic())
            if service and name in {'close_repeat_world','restart','start','raid_start'}:
                service['phase'] = ('folding' if name=='close_repeat_world' else
                                    'preparing' if name=='restart' else 'started')
                self.world_cycle.save()
            if name.startswith('dungeon_scroll_'):
                # Short, slow swipe avoids flinging past Steel into Punisher.
                end=(xy[0],round(xy[1]+(-1 if name.endswith('down') else 1)*fresh_image.height*(120/562)))
                self.device.drag(xy,end,duration_ms=350)
                record_scroll(self,name,fresh,now)
            elif name=='village_drag_up':
                # 2026-12-13 칸다소바: pan the village (finger up = buildings move up) from empty ground.
                end=(xy[0],max(round(fresh_image.height*(90/562)),round(xy[1]-fresh_image.height*(150/562))))
                self.device.drag(xy,end,duration_ms=450)
            else:self.device.tap(xy)
            record_raid_input(self,name,fresh,now)
            if name=='close_repeat_world':self.repeat_closed_at=time.monotonic()
            self.record_navigation_input(name, fresh)
            if self.remote_ticket and self.remote_ticket['action'].startswith('dungeon:'):
                if name=='confirm_stop_battle':self.remote_ticket['phase']='stopping'
                elif name=='cancel_preparation':self.remote_ticket['phase']='returning'
                elif name in {'open_repeat','return_home_map'}:self.remote_ticket['phase']='requested'
                elif name=='close_repeat_world' and self.remote_ticket.get('channel_repeat'):
                    self.remote_ticket['scout_home_checked']=True
                elif name=='choose_hard':self.remote_ticket['phase']='selected'
                elif name in {'start','raid_start'}:self.remote_ticket['phase']='started'
            if name in {'open_sell','cancel_sell','confirm_sell','confirm_sale_warning','check_sale_warning_dont_show'} and hasattr(self.device,'park_pointer'):
                # The next sale control occupies the same spot. Remove our
                # hover using verified host chrome before recognizing it.
                self.device.park_pointer()
            if name in {'open_charge','charge_shop'} and self.channel_repeat_charge(fresh):
                self.channel_charge_route=True
            if name=='close_shop':
                self.balance_probe_active=False
                if getattr(self,'no_crystal_shop_close',False):
                    from .crystal_policy import DISABLED_TEXT
                    self.no_crystal_shop_close=False;self.channel_charge_route=False
                    if self.remote_ticket:
                        self.finish_remote('failed',self.name+': '+DISABLED_TEXT)
                    # Leave the preparation/notice the same way a game energy notice is left.
                    self.arena_cycle.energy_return=True
                    self.store.flag(self.id,'energy_notice_return',True)
                    self.arena_cycle.enter_energy_hold('crystal_spending_disabled')
                    self.history.append((time.time(), name))
                    self.last_action=name
                    self.expected=None
                    LOG.info('%s action=close_shop (crystal spending disabled) -> energy hold',self.id)
                    return
                scoped_shortage=(self.channel_charge_route and not self.recharge_confirmed
                                 and 'balance' in fresh.facts and self.integer(fresh.facts,'balance')<200)
                self.channel_charge_route=False
                if scoped_shortage:
                    # Wait for natural energy instead of pausing, so the Arena
                    # wing check/drain keeps running (user policy 2026-11-09).
                    if self.remote_ticket:
                        self.finish_remote('failed',self.name+': 크리스탈 200개 미만 · 충전 없이 번개 회복 대기 (아레나 날개는 계속 소모)')
                    self.arena_cycle.enter_energy_hold('channel_repeat_insufficient_crystals')
                    self.expected=None
                    return
            if name=='open_remote_charge' and self.remote_ticket:self.remote_ticket['phase']='opening'
            if name in {'start','raid_start'}:
                self.recharge_confirmed = False
                self.restarts += 1
                self.progress = {'count': None, 'total': None, 'updated': None}
                self.progress_candidate = None
            self.history.append((time.time(), name))
            self.expected, self.deadline = following, (time.monotonic() if realtime else now) + self.cfg['transition_timeout']
            self.streak = 0
            LOG.info('%s action=%s next=%s', self.id, name, following)

    def track_energy(self,o):
        """Sum verified energy drops (runs) and +250..+350 jumps (300 purchases)."""
        red=o.facts.get('red_energy')
        if type(red) is int and 0<=red<=2000:
            # 2026-11-13 user: red energy (Inferas, 5 per run) spent per day.
            last_red=getattr(self,'_red_seen',None);self._red_seen=(red,time.time())
            if last_red and time.time()-last_red[1]<=900 and 0<last_red[0]-red<=100:
                from .battle_log import shared
                shared(self.cfg['data_dir']).energy(self.id,red_used=last_red[0]-red)
        value=o.facts.get('energy')
        value=int(value) if str(value).isdecimal() else None
        if value is None or o.state not in {'running','finished','sold','dungeon_home','restart','shop','purchase_done'}:return
        last=getattr(self,'_energy_seen',None);self._energy_seen=(value,time.time())
        if not last or time.time()-last[1]>900:return
        from .battle_log import shared,MAX_STEP
        delta=value-last[0]
        if 0<-delta<=MAX_STEP:shared(self.cfg['data_dir']).energy(self.id,used=-delta)
        elif 250<=delta<=350:shared(self.cfg['data_dir']).energy(self.id,purchased=delta)

    def leave_finished_world_lobby(self,world,now):
        """2026-11-13 user: after the World Arena request was finished the
        account sat in the RTA lobby (11-12: 28 min) while completed repeat /
        exploration badges waited. Leave once the batch is done; the village
        then settles the dungeon/exploration and normal management resumes."""
        cycle=self.world_cycle;task=getattr(cycle,'task',{}) or {}
        if self.account.get('observation_only') or self.account.get('activity_mode')=='world_arena_only':return False
        if not task.get('no_more_matches') or world.get('stage')!='lobby':return False
        # 2026-11-22 14:04 account3: the finished lobby was never left and nothing said why.
        # A dungeon/Ameria request (dungeon:*) continues in the village, so it no longer
        # keeps the account in the lobby (both waited on each other).
        ticket=str((self.remote_ticket or {}).get('action',''))
        block=('world_cycle_active' if cycle.active else 'start_requested' if task.get('start_requested')
               else 'activity' if self.activity.active
               else 'remote_ticket:'+ticket if self.remote_ticket and not ticket.startswith('dungeon:')
               else 'operation' if self.operation or self.store.unresolved(self.id) else None)
        if block is None and not cycle.leave_for_activity(self.last_image,now):
            block='leave:'+str(getattr(cycle,'leave_block','') or 'unknown')
        if block:
            if now-getattr(self,'_world_leave_block_logged',-1e9)>60:
                self._world_leave_block_logged=now
                LOG.info('%s world_arena finished lobby not left yet: %s',self.id,block)
            return False
        if now-getattr(self,'_world_leave_logged',-1e9)>60:
            self._world_leave_logged=now
            LOG.info('%s world_arena request finished; leaving the lobby for normal management',self.id)
        return True

    def observe_navigation_result(self, observation):
        attempt = self.navigation_attempt
        if (attempt and observation.state not in {'unknown', 'loading', 'waiting'}
                and (observation.state, observation.facts.get('menu')) != attempt['source']):
            # A real menu/state transition acknowledges navigation. Optional
            # OCR, moving monsters and a countdown on the same village do not.
            self.navigation_attempt = None

    def navigation_input_allowed(self, name, observation):
        if name not in {'select_battle_facility', 'open_active_battle', 'open_repeat'}:
            return True
        attempt = self.navigation_attempt
        if (attempt and attempt['action'] == name
                and attempt['source'] == (observation.state, observation.facts.get('menu'))
                and attempt['count'] >= 3):
            self.store.event(self.id, {'kind': 'navigation_input_unacknowledged',
                'action': name, 'state': observation.state,
                'menu': observation.facts.get('menu'), 'attempts': attempt['count']})
            self.pause('navigation_input_unacknowledged')
            return False
        return True

    def rta_dungeon_service_holds(self, service, observation, now):
        state = observation.state
        safe = not self.operation and not self.store.unresolved(self.id)
        # A completed Inferas window cannot be hidden with unprocessed rewards.
        # Cancel the discard prompt, then use the existing audited sale/exit
        # controller instead of waiting forever in the folding phase.
        if state in {'dungeon_rewards_pending','dimension_rewards_pending'} and safe:
            if service.get('pending_cancel_attempts',0)>=3:
                self.pause('world_arena_dungeon_service_unverified');return True
            point = observation.facts.get('cancel_xy') or observation.facts.get('arena_xy')
            if point and self.arena_cycle.tap(observation,'cancel_unsettled_rewards',point,now):
                service.update(phase='opening',at=time.time())
                service['pending_cancel_attempts']=service.get('pending_cancel_attempts',0)+1
                self.expected=None
                self.world_cycle.save()
            return True
        if state=='dimension_finished' and safe and service['phase']!='dimension_exit':
            cycle=self.dimension_cycle;facts=observation.facts
            if facts.get('region') not in cycle.task.get('regions',[]) or facts.get('stage')!=5:
                self.pause('world_arena_dungeon_service_unverified');return True
            cycle.task.update(enabled=True,sale_verified=False)
            cycle.begin_exit()
            cycle.task['exit_reason']='world_arena_completed_dimension';cycle.save()
            service.update(phase='dimension_exit',at=time.time())
            self.expected=None;self.world_cycle.save()
            return True
        if service['phase']=='dimension_exit':
            handled=self.dimension_cycle.tick(observation,now)
            if self.dimension_cycle.active:
                return handled   # False delegates only the audited sale screens.
            target=self.store.flag(self.id,'dungeon')
            if target not in SUPPORTED_DUNGEONS:
                self.pause('world_arena_dungeon_service_unverified');return True
            service.update(phase='settling' if state in {'finished','sold'} else 'preparing',
                           target=target,at=time.time(),dimension_settled=True)
            if self.energy_seen is not None and 0<=time.time()-self.energy_seen<=60:
                service['energy_snapshot']={'value':self.last_energy,'at':self.energy_seen}
            self.expected=None;self.world_cycle.save()
            return False
        if (service.get('dimension_settled') and service['phase']=='preparing'
                and state in {'dungeon_home','dungeon_map','dungeon_return','dungeon_world','dungeon_list'}):
            if str(observation.facts.get('energy')).isdecimal():
                service['energy_snapshot']={'value':observation.facts['energy'],'at':time.time()}
                self.world_cycle.save()
            return False   # Existing saved-dungeon navigation and 50-energy gate.
        if time.time()-service['at'] > 120:
            # 2026-11-10: both accounts paused here mid World Arena (account2 on
            # the charge-method dialog after 'buying 300', account1 on the
            # village). Record why, then fold the service instead of stopping
            # the account: the dungeon can wait, the arena batch should not.
            LOG.warning('%s world_arena dungeon service timed out phase=%s state=%s expected=%s operation=%s last_action=%s facts=%s',
                        self.id,service.get('phase'),state,self.expected,bool(self.operation),self.last_action,
                        {k:v for k,v in observation.facts.items() if k in ('dungeon','energy','menu','battle_supported')})
            if not self.operation and not self.store.unresolved(self.id) and not service.get('timeout_fold'):
                if state in {'dungeon_home','dungeon_map','arena_lobby'}:
                    self.world_cycle.finish_dungeon_service()
                    self.world_cycle.task['dungeon_service_retry_at']=time.time()+1800
                    self.world_cycle.save()
                    return True
                point=(observation.facts.get('charge_close_xy') if state=='charge_method'
                       else self.activity.point('close_shop') if state=='shop' else None)
                if state in {'dungeon_world','dungeon_list'}:
                    # 2026-12-07 10:31 account2: the empty repeat window (world tab, nothing to settle) was still open
                    # when the restored 'opening' service timed out -> paused. Close it through 'canceling' instead.
                    service.update(phase='canceling',at=time.time(),timeout_fold=True)
                    self.expected=None
                    self.world_cycle.save()
                    return True
                if state in {'finished','sold'} or (point and self.arena_cycle.tap(observation,'close_service_energy_notice',point,now)):
                    service.update(phase='canceling',at=time.time(),timeout_fold=True)
                    self.expected=None
                    self.world_cycle.save()
                    return True
                if point:return True   # the close tap is still waiting for a stable frame
            self.pause('world_arena_dungeon_service_unverified')
            return True
        if (service['phase']=='opening' and state=='dungeon_home' and observation.facts.get('menu')=='repeat'
                and safe and 'open_repeat' in self.rec.profile.get('actions',{})):
            # 2026-12-06 18:22 account1 (also 11-10 account1, 11-26 account2, 11-28 account3): the village
            # route tapped the COMPLETE battle building, the battle menu opened on its repeat tab, and
            # nothing pressed '연속전투' -> 120 s timeout, no sale, 30 min retry wait. Open the existing
            # repeat window only (fresh-frame checked); the result screen keeps the audited sale flow.
            if service.get('open_repeat_taps',0)<3 and time.time()-service.get('open_repeat_at',0)>=5:
                p=self.rec.profile
                point=[round(p['actions']['open_repeat'][i]*(1000,562)[i]/p['size'][i]) for i in range(2)]
                if self.arena_cycle.tap(observation,'service_open_repeat',point,now):
                    service['open_repeat_taps']=service.get('open_repeat_taps',0)+1
                    service['open_repeat_at']=time.time()
                    self.expected=None
                    self.world_cycle.save()
                    LOG.info('%s world_arena dungeon service: opened the repeat window from the village menu',self.id)
            return True
        if (service['phase']=='opening' and state in {'dungeon_world','dungeon_list'} and service.get('open_repeat_taps')
                and safe):
            # 2026-12-07 10:24 account2: the village showed a completed building, '연속전투' opened an EMPTY repeat
            # window (world-map tab, "연속 전투를 진행할 던전을 선택하세요" - nothing running or finished), no rule handled
            # it -> 120 s timeout -> paused world_arena_dungeon_service_unverified. Nothing to settle: close the window
            # (existing 'canceling' -> close_repeat_world -> folding) and let World Arena go on.
            LOG.info('%s world_arena dungeon service: repeat window has nothing to settle, closing it',self.id)
            service.update(phase='canceling',at=time.time())
            self.expected=None
            self.world_cycle.save()
            return True
        if (state=='dimension_running' and service['phase'] in {'opening','settling','started'}
                and not self.operation and not self.store.unresolved(self.id)):
            # 2026-11-10: a dimension batch left running for World Arena. Hide
            # its window (rewards stay for the normal dimension sale later) and
            # do not reopen it for the rest of this World Arena run.
            point = self.activity.point('close_repeat_world')
            if point and self.arena_cycle.tap(observation,'close_repeat_world',point,now):
                service['phase']='folding';service['dimension_left']=True
                self.world_cycle.task['dimension_badge_ignored_until']=time.time()+4*3600
                self.world_cycle.save()
            return True
        if service['phase']=='folding':
            f = self.world_cycle.facts(self.last_image, time.monotonic())
            if isinstance(f,dict) and f.get('verified') is True and f.get('stage')=='lobby':
                self.world_cycle.finish_dungeon_service(lobby_verified=True)
            elif state in {'dungeon_home','dungeon_map','arena_lobby'}:
                self.world_cycle.finish_dungeon_service()
            return True
        if state=='running' and service['phase'] in {'opening','started','preparing','settling'}:
            if service['phase'] in {'preparing','settling'} and not (
                    observation.facts.get('battle_supported') is True and service.get('target')
                    and observation.facts.get('dungeon')==service['target']):return True
            if (service['phase']!='opening' and observation.facts.get('dungeon') not in {None,service.get('target')}
                    or observation.facts.get('battle_supported') is False):
                self.pause('world_arena_dungeon_service_unverified')
                return True
            if not self.operation and not self.store.unresolved(self.id):
                if (service.get('dimension_settled') and self.remote_ticket
                        and self.remote_ticket.get('initial') and self.remote_ticket.get('phase')=='started'
                        and observation.facts.get('dungeon')==service.get('target')
                        and observation.facts.get('battle_supported') is True):
                    self.store.flag(self.id,'dungeon',service['target'])
                    self.finish_remote('succeeded',self.name+': 차원 보상 정리 후 일반 던전 재시작 확인')
                point = self.activity.point('close_repeat_world')
                if point and self.arena_cycle.tap(observation,'close_repeat_world',point,now):
                    service['phase']='folding'
                    self.world_cycle.save()
            return True
        if (service['phase'] in {'preparing','started'} and state in {'charge_method','dungeon_energy_notice'}
                and not self.operation and not self.store.unresolved(self.id)):
            point = observation.facts.get('charge_close_xy' if state=='charge_method' else 'arena_xy')
            if point and self.arena_cycle.tap(observation,'close_service_energy_notice',point,now):
                service['phase']='canceling'
                self.expected = None
                self.world_cycle.save()
            return True
        if service['phase']=='charging':
            # The guarded purchase flow owns the charge/shop screens. Once the
            # completed-dungeon screen returns, resume the normal sale→restart.
            # 2026-11-10 account2: the result screen was still visible for one
            # frame after 'open_charge'; that frame ended the charge early and
            # the charge-method dialog then waited 120 s in 'settling'.
            if state in {'finished','sold'} and self.last_action!='open_charge':
                service.update(phase='settling', charged=True)
                self.world_cycle.save()
            return False
        if service['phase']=='settling' and state in {'charge_method','shop','purchase_confirm','purchase_done'}:
            return False   # a purchase screen during settling belongs to the guarded purchase flow
        if service['phase']=='canceling':
            f = self.world_cycle.facts(self.last_image, time.monotonic())
            if isinstance(f,dict) and f.get('verified') is True and f.get('stage')=='lobby':
                self.world_cycle.finish_dungeon_service(lobby_verified=True)
                return True
            if state in {'dungeon_home','dungeon_map','arena_lobby'}:
                self.world_cycle.finish_dungeon_service()
            elif state in {'restart','dungeon_restart','finished','sold','dungeon_world','dungeon_list'}:
                action = ('cancel_preparation' if state in {'restart','dungeon_restart'} else
                          'close_map_list' if state=='dungeon_list' else 'close_repeat_world')
                point = self.activity.point(action)
                if point and self.arena_cycle.tap(observation,action,point,now):
                    if action == 'close_repeat_world':
                        service['phase']='folding'
                        self.world_cycle.save()
            return True
        if state in {'finished','sold'}:
            if observation.facts.get('battle_supported') is False:
                self.pause('world_arena_dungeon_service_unverified')
                return True
            if service['phase']=='opening':
                service['phase']='settling'
                self.world_cycle.save()
            return service['phase']!='settling'
        if service['phase']=='settling' and state in {'sell_select','sell_confirm','sale_warning'}:
            expected = self.expected or set()
            return not (state in expected or (state=='sell_select' and 'verify_sale_selection' in expected)
                        or self.operation and state in {'sell_select','sale_warning'})
        if service['phase']=='preparing' and state in {'restart','dungeon_restart'}:
            if service.get('dimension_settled'):
                # Red energy in the Inferas result never authorizes a yellow-
                # energy restart. The preparation often has no resource facts.
                snapshot=service.get('energy_snapshot') or {}
                energy=observation.facts.get('energy')
                if energy is None and 0<=time.time()-snapshot.get('at',0)<=60:
                    energy=snapshot.get('value')
                if not str(energy).isdecimal() or int(energy)<50:
                    service.update(phase='canceling',at=time.time())
                    if self.remote_ticket and self.remote_ticket.get('initial'):
                        self.finish_remote('cancelled',self.name+': 노란 번개 50 이상 확인 후 던전 재개 · 월드아레나 복귀')
                    self.expected=None;self.world_cycle.save()
                    return True
            return False
        return True

    def record_navigation_input(self, name, observation):
        if name not in {'select_battle_facility', 'open_active_battle', 'open_repeat'}:
            return
        source = (observation.state, observation.facts.get('menu'))
        previous = self.navigation_attempt
        count = previous['count'] if previous and previous['action'] == name and previous['source'] == source else 0
        self.navigation_attempt = {'action': name, 'source': source, 'count': count + 1}

    def defer_user_input(self, reason):
        # Uncertain operations must retain their existing reconciliation path.
        if self.operation:
            return False
        if not self.user_wait_reason:
            LOG.info('%s waiting for user control: %s', self.id, reason)
        self.user_wait_reason = reason
        self.user_wait_clock = time.monotonic()
        self.streak, self.last_signature = 0, None
        return True

    def extend_user_wait(self):
        if self.user_wait_clock is None:
            return
        now = time.monotonic()
        elapsed = max(0, now - self.user_wait_clock)
        if self.expected: self.deadline += elapsed
        for field in ('unrecognized_since', 'loading_since', 'numeric_wait_since'):
            value = getattr(self, field)
            if value is not None: setattr(self, field, value + elapsed)
        self.user_wait_clock = now

    def observe_battle_motion(self, image, state, now):
        # Only a continuously identical battle area indicates a stalled frame.
        # This is a display/input guard, never permission to restart the game.
        if state not in {'running','dimension_running'}:
            self.battle_frame_signature = None
            self.battle_frame_changed_at = None
            self.frame_stalled = False
            return
        width, height = image.size
        area = image.crop((int(width*.06), int(height*.32), int(width*.60), int(height*.80)))
        signature = hashlib.sha256(area.resize((64,48)).convert('RGB').tobytes()).digest()
        if signature != self.battle_frame_signature:
            self.battle_frame_signature = signature
            self.battle_frame_changed_at = now
            if self.frame_stalled:
                LOG.info('%s battle frame moving again', self.id)
            self.frame_stalled = False
        elif self.battle_frame_changed_at is not None:
            stalled = now - self.battle_frame_changed_at >= 60
            if stalled and not self.frame_stalled:
                LOG.warning('%s battle frame unchanged for 60 seconds', self.id)
            self.frame_stalled = stalled

    def record_progress(self, result):
        # Failed reads never erase the last verified count or refresh its age.
        if not result:
            self.progress_candidate = None
            return
        count, total = result.get('count'), result.get('total')
        if (isinstance(count, bool) or isinstance(total, bool) or
                not isinstance(count, int) or not isinstance(total, int) or
                not 0 <= count <= total <= 30 or total == 0):
            self.progress_candidate = None
            return
        old = self.progress
        if old.get('count') is not None and (total != old.get('total') or count < old['count']):
            key = (count, total)
            previous, streak = self.progress_candidate or (None, 0)
            self.progress_candidate = (key, streak + 1 if previous == key else 1)
            if self.progress_candidate[1] < 2:
                return
        self.progress_candidate = None
        self.progress = {'count': count, 'total': total, 'updated': time.time()}
        if result.get('source')=='building':self.progress['source']='building'

    def note_stage_times(self,marks):
        """Design 41 (12-10): per-stage ms from the capture to the World Arena decision, p50/p90 per 150 ticks."""
        try:
            acc=self.__dict__.setdefault('_stage_ms',{})
            for (_,a),(name,b) in zip(marks,marks[1:]):acc.setdefault(name,[]).append((b-a)*1000)
            acc.setdefault('total',[]).append((time.monotonic()-marks[0][1])*1000)
            if len(acc['total'])>=150:
                q=lambda v:'%d/%d'%(sorted(v)[len(v)//2],sorted(v)[int(len(v)*.9)])
                LOG.info('%s tick stage ms p50/p90 before world arena: %s',self.id,' '.join('%s=%s'%(k,q(v)) for k,v in acc.items()))
                self._stage_ms={}
        except Exception:
            pass

    def poll_delay(self):
        idle = self.cfg['poll_seconds']
        active = self.cfg.get('active_poll_seconds', min(.15, idle))
        if self.paused.is_set() or self.emergency.is_set() or getattr(self, 'user_wait_reason', ''):
            return idle
        if self.world_cycle and self.world_cycle.active:return .05
        if self.state=='dimension_running' and self.dimension_cycle.active:return idle
        # 2026-12-09 v1.1.1 (design 39): the idle village was scanned every 0.1 s because an 8-hour exploration
        # counts as an active cycle; cpu-latest 16:07 showed account1 91 % and account2 94 % of a core each while
        # just waiting in the village. No transition expected, no input for 8 s -> the normal 1 s poll.
        if (self.state=='dungeon_home' and not self.expected and not getattr(self,'operation',None)
                and not self.remote_ticket and not getattr(self,'boot_preparing',False)
                and time.time()-(self.history[-1][0] if self.history else 0)>8):
            return idle
        # 2026-12-15 design 41 (user: "시탑돌리는데 반응도 늦고 인식도늦어"): a Trial run waited the idle 1 s
        # after every 'unknown' transition frame between its result/chest/loot/next-floor taps.
        if (self.expected or self.activity.active or self.exploration_cycle.active
                or getattr(getattr(self,'tower_cycle',None),'active',False)
                or (self.world_cycle and self.world_cycle.task.get('start_requested'))):
            return active
        # Deferred resource checks and inactive World Arena telemetry do not
        # require rapid scans while waiting for the game or the user.
        if self.remote_ticket:
            return idle if self.remote_ticket.get('phase')=='energy_wait' else active
        if self.state.startswith('world_arena_'):
            return idle
        if self.arena_cycle.phase or self.state not in {'waiting', 'running', 'unknown'}:
            return active
        if self.state == 'running' and self.account.get('recharge', {}).get('enabled') and not self.crystal_blocked:
            if self.last_energy is not None and int(self.last_energy) < 100:
                return active
        return idle

    def run(self):
        previous_start=None
        while not self.stop.is_set():
            started=time.monotonic();clock=time.perf_counter()
            if previous_start is not None:self.perf_note('gap',clock-previous_start)
            previous_start=clock
            try:
                self.extend_user_wait()
                self.tick()
                if self.user_wait_reason:
                    LOG.info('%s user control released; checking fresh frames', self.id)
                    self.user_wait_reason, self.user_wait_clock = '', None
            except Exception as exc:
                if isinstance(exc,WindowsInputError) and str(exc)=='windows_realtime_yield':
                    self.observe_during_priority()
                    self.stop.wait(.02)
                    continue
                if (isinstance(exc, WindowsInputError) and str(exc) in {'windows_user_active', 'windows_window_obscured', 'windows_window_minimized', 'windows_focus_denied',
                            'windows_geometry_changed', 'windows_viewport_too_small', 'windows_viewport_offscreen',
                            'windows_focus_changed', 'windows_frame_expired'}
                        and not self.paused.is_set() and self.defer_user_input(str(exc))):
                    self.stop.wait(self.cfg['poll_seconds'])
                    continue
                # Only internal ValueErrors contain user-safe reasons.
                if isinstance(exc, WindowsInputError) and str(exc) == 'windows_emergency_stop':
                    if self.stop.is_set() and not self.operation:
                        return
                    self.emergency.set()
                reason = 'adb_disconnected' if isinstance(exc, ADBConnectionError) else str(exc) if isinstance(exc, ValueError) else f'worker_error:{type(exc).__name__}'
                if reason.startswith('worker_error:'):
                    # 2026-11-20 19:57 account1 (Trial of Tower): the traceback was never
                    # logged, so the failing line could not be found.
                    LOG.exception('%s worker error (state=%s)', self.id, getattr(self, 'state', None))
                self.pause(reason)
            delay=self.poll_delay()
            if delay<self.cfg['poll_seconds']:
                elapsed=time.monotonic()-started
                if self.world_cycle and self.world_cycle.active:
                    if self.cfg.get('input_backend')=='mumu_direct':
                        delay=max(0,delay-elapsed)
                else:
                    # Count scan time toward the general active poll interval
                    # but yield briefly when a scan overruns its time budget.
                    delay=max(min(.01,delay),delay-elapsed)
            self.perf_note('tick',time.perf_counter()-clock)
            self.perf_note('sleep',delay)
            self.stop.wait(delay)

    def close_stray_screen(self):
        """Close a known accidental popup (see swmanager.stray_screens)."""
        if (self.cfg.get('mode')!='live' or self.operation or self.store.unresolved(self.id)
                or self.paused.is_set() or self.emergency.is_set() or self.stop.is_set()
                or self.last_image is None):return False
        if time.monotonic()-getattr(self,'stray_closed_at',-1e9)<2:return False
        from .stray_screens import detect
        if not detect(self.last_image):return False
        fresh=self.device.capture()   # input is only accepted against a fresh frame
        found=detect(fresh)
        if not found:return False
        screen,point=found
        self.stray_closed_at=time.monotonic()
        self.device.tap(point)
        self.last_image=fresh;self.history.append((time.time(),'close_'+screen))
        LOG.warning('%s closed stray screen=%s at=%s',self.id,screen,point)
        return True

    def recover_sale_home(self,o,now):
        """Open only the existing reward view; never replay a sale or purchase."""
        if (not self.recovering_sale or not self.operation or o.state!='dungeon_home'
                or self.exploration_cycle.active or self.paused.is_set()
                or self.emergency.is_set() or self.stop.is_set()):return False
        rows=self.store.unresolved(self.id)
        if len(rows)!=1 or rows[0][:2]!=(self.operation,'sale'):return True
        f=o.facts;point=f.get('battle_button');name='recover_sale_open_active'
        if not point and f.get('menu')=='repeat':
            p=self.rec.profile;point=[p['actions']['open_repeat'][i]*(1000,562)[i]/p['size'][i] for i in range(2)]
            name='recover_sale_open_repeat'
        elif not point:point=f.get('facility_button');name='recover_sale_select_facility'
        if not point:return True
        if self.streak<self.cfg['stable_frames'] or self.cfg['mode']!='live':return True
        item=self.store.flag(self.id,'sale_reopen') or {}
        if item.get('operation')!=self.operation:item={'operation':self.operation,'attempts':{}}
        count=item['attempts'].get(name,0)
        if count>=3:self.pause('sale_result_uncertain: 결과창 재진입 확인 필요');return True
        if now-getattr(self,'sale_reopen_at',-1e9)<5:return True
        if self.arena_cycle.tap(o,name,point,now):
            item['attempts'][name]=count+1;self.store.flag(self.id,'sale_reopen',item);self.sale_reopen_at=now
        return True

    def retire_stale_sale_for_entry(self):
        """World Arena start from the village/arena lobby: retire a stale sale.

        2026-11-10 account1: a 23:29 rune sale stayed 'uncertain' after the
        result screen was left, and every World Arena start was rejected with
        '이전 구매·판매 결과 확인이 필요합니다'. A sale cannot be replayed once its
        reward screen is gone, so retain it as unverified (like a later battle
        does). Any purchase still blocks.
        """
        rows=self.store.unresolved(self.id)
        if not rows or any(kind!='sale' for _,kind,_ in rows):return False
        if self.operation and self.operation not in {oid for oid,_,_ in rows}:return False
        for oid,_,status in rows:
            self.store.finish(oid,'unverified')
            self.store.event(self.id,{'kind':'sale_retired_for_world_arena','operation':oid,'previous':status,
                                      'result':'unverified','reason':'reward screen left; sale cannot be replayed'})
        self.operation=None;self.recovering_sale=False;self.expected=None
        LOG.info('%s stale sale retained as unverified before World Arena entry',self.id)
        return True

    SALE_SCREENS={'finished','sold','sell_select','sell_confirm','sale_warning'}

    def retire_stale_sale_on_request(self):
        """An explicit arena/dungeon request away from any reward screen.

        2026-11-10 account1: after a PC reboot the 23:29 sale was still
        'uncertain', so '아레나 날개소모 후 던전 복귀' was refused with
        '현재 작업 결과 확인 후 날개소모를 요청해 주세요'. Only sale-only ledgers
        on a screen that is not a reward/sale screen are retired.
        """
        rows=self.store.unresolved(self.id)
        if not rows or any(kind!='sale' for _,kind,_ in rows):return False
        image=self.device.observe() if hasattr(self.device,'observe') else self.device.capture()
        if self.rec.recognize(image).state in self.SALE_SCREENS:return False
        return self.retire_stale_sale_for_entry()

    def retire_recovered_sale(self,o):
        """A later battle cannot prove an earlier sale; retain it as unverified.

        Run before activity owners, which may otherwise consume running frames
        forever and attach the interrupted sale to a later reward batch.
        """
        if (not self.recovering_sale or not self.operation or self.exploration_cycle.active
                or self.streak<self.cfg['stable_frames'] or o.state not in {'running','dimension_running'}
                or self.paused.is_set() or self.emergency.is_set() or self.stop.is_set()):return
        rows=self.store.unresolved(self.id)
        if len(rows)!=1 or rows[0][:2]!=(self.operation,'sale'):return
        fresh=self.rec.recognize(self.device.capture())
        if (fresh.state,fresh.facts)!=(o.state,o.facts):return
        if self.paused.is_set() or self.emergency.is_set() or self.stop.is_set():return
        oid=self.operation
        self.store.finish(oid,'unverified')
        self.store.event(self.id,{'kind':'sale_recovery_later_battle','operation':oid,'state':o.state,
                                  'result':'unverified','reason':'later battle observed; previous sale not confirmed'})
        self.operation=None;self.recovering_sale=False;self.expected=None
        LOG.info('%s previous sale retained as unverified after a fresh later battle',self.id)

    def red_energy_status(self):
        """Latest red (dimension) energy: home-screen snapshot or the running dimension batch."""
        snap=self.store.flag(self.id,'red_energy_snapshot') or {}
        task=self.dimension_cycle.task or {}
        rows=[(snap.get('updated') or 0,snap.get('value')),(task.get('energy_updated') or 0,task.get('red_energy'))]
        rows=[r for r in rows if type(r[1]) is int]
        if not rows:return {'red_energy':None,'red_energy_updated':None}
        stamp,value=max(rows,key=lambda r:r[0])
        return {'red_energy':value,'red_energy_updated':stamp or None}

    def status(self):
        n, used = self.store.usage(self.id, self.period())
        recovery = self.paused.is_set()
        ameria = self.ameria_snapshot
        display = getattr(self, 'ameria_display', None) or {}
        if display.get('updated', 0) > (ameria or {}).get('updated', 0):
            ameria = display   # dashboard only: newest reading from any screen
        remaining = max(0, int(self.next_recovery_check - time.monotonic() + .999)) if recovery else None
        return {'id': self.id, 'name': self.name, 'state': ('screen_stalled' if self.frame_stalled else self.state), 'paused': self.paused.is_set(),
                'challenge':self.challenge.summary(),
                'daily_startup':dict(getattr(self,'daily_startup',{})),
                'rune_inventory_hold':self.store.flag(self.id,'rune_inventory_hold') or {},
                'morning_routine':self.store.flag(self.id,'morning_routine') or {},
                'world_boss':dict(self.world_boss.task),
                'world_boss_daily':self.world_boss.daily(),
                'world_boss_auto':bool(self.store.flag(self.id,'world_boss_auto')),
                'world_boss_available':self.world_boss.available_info(),
                'summoner_name':self.account.get('summoner_name'),
                'activity_mode':self.account.get('activity_mode','normal'),
                'observation_only':bool(self.account.get('observation_only')),
                'manual_world_arena':self.store.flag(self.id,'world_arena_manual_validation') or {},
                'pause_event_id': self.pause_event_id,
                'resolution': list(self.last_image.size) if self.last_image is not None else None,
                'reason': self.reason or self.user_wait_reason or ('screen_stalled' if self.frame_stalled else '') or ('crystal_recharge_blocked' if self.crystal_blocked and not self.dimension_cycle.active else ''), 'frame_stalled': self.frame_stalled, 'user_wait': bool(self.user_wait_reason), 'last_action': self.last_action,
                'progress': dict(self.progress),
                'dungeon':self.store.flag(self.id,'dungeon'),
                'dungeon_change_pending':self.store.flag(self.id,'dungeon_change_pending'),
                'dungeon_energy_wait':(self.remote_ticket or {}).get('phase') == 'energy_wait',
                'energy_hold':bool(getattr(self.arena_cycle,'energy_hold',None)),
                'world_arena':dict(self.world_cycle.task) if self.world_cycle else {},
                'tower':dict(self.tower_cycle.task),
                'dimension':dict(self.dimension_cycle.task),
                'exploration':dict(self.exploration_cycle.task),
                'observed_activity':dict(self.observed_activity),
                'observation_error':self.observation_error,
                'activity':dict(self.activity.task),
                'arena_phase':self.arena_cycle.phase,
                'arena_inflight':bool(self.arena_cycle.pending_start),
                'arena_opponent_pending':(getattr(self.arena_cycle,'match_scan',None) or {}).get('pending') is not None,
                'arena_returning':bool(self.arena_cycle.request and self.arena_cycle.request.get('returning')),
                'wings':self.arena_cycle.wings_snapshot.get('count'),
                'wings_updated':self.arena_cycle.wings_snapshot.get('updated'),
                **self.red_energy_status(),
                'blessing_mode':self.store.flag(self.id,'blessing_mode') or {},
                'ameria_remaining':ameria.get('count'),
                'ameria_updated':ameria.get('updated'),
                'crystal_balance':(getattr(self,'crystal_snapshot',None) or {}).get('count'),
                'exploration_timer':self.exploration_cycle.timer_view(),
                'dimension_arena':dict(self.dimension_arena.task),
                'arena_tier':self.store.flag(self.id,'arena_tier') or {},
                'arena_refresh':self.arena_refresh_view(),
                'crystal_updated':(getattr(self,'crystal_snapshot',None) or {}).get('updated'),
                'restarts': self.restarts, 'last_seen': self.last_seen,
                'image_seen':self.last_image_seen,
                'energy': (self.frame or {}).get('facts', {}).get('energy', self.last_energy),
                'energy_updated': self.energy_seen,
                'balance': (self.frame or {}).get('facts', {}).get('balance'),
                'recovery_in_seconds': remaining, 'last_recovery_check': self.last_recovery_check,
                'purchase_count': n, 'crystals': used, 'crystal_blocked':self.crystal_blocked,
                'recharge_min_crystals':self.recharge_floor(),'unresolved': self.store.unresolved(self.id)}
