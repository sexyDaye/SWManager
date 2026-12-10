import argparse
import getpass
import json
import logging
import platform
import threading
import time
from pathlib import Path
from .windows_input import make_devices, WindowsMouse
from .windows_setup import inventory
from .engine import Worker, validate_config
from .notify import Kakao, Notifier, SERVICE, vault
from .store import Store
from .vision import Recognizer
from .lock import ProcessLock
from .reports import interval_minutes, format_report


def load_config(path):
    path = Path(path).resolve()
    c = json.loads(path.read_text(encoding='utf-8'))
    if c.get('input_backend') not in ('windows','mumu_direct'):
        raise ValueError('이 프로젝트는 Windows 입력 설정만 지원합니다')
    c['_config_path'] = str(path)
    base = path.parent
    c['data_dir'] = str((base / c['data_dir']).resolve())
    # 2026-12-09 design 36: the game account logged in on a slot (e.g. 3번 창 훈익) overlays its own settings.
    from .game_identity import apply as apply_identity
    apply_identity(c)
    for a in c.get('accounts', []):
        if a.get('enabled'):
            a['profile'] = str((base / a['profile']).resolve())
    return c


class Manager:
    def __init__(self, cfg):
        self.cfg = cfg
        self.emergency = threading.Event()
        self.control_lock = threading.RLock()
        path = Path(cfg['data_dir'])
        path.mkdir(parents=True, exist_ok=True)
        self.process_lock = ProcessLock(path / 'manager.lock')
        # 2026-12-09 v1.1.0: earlier days' lines move to data-runtime/logs/ (design 38).
        try:
            from .log_archive import archive
            self.archived_days = archive(path)
        except Exception:
            self.archived_days = []
        logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s',
                            handlers=[logging.FileHandler(path / 'runtime.log', encoding='utf-8'), logging.StreamHandler()])
        active = validate_config(cfg)
        recognizers = []
        for a in active:
            rec = Recognizer(a['profile'], cfg.get('tesseract_path'))
            if cfg['mode'] == 'live' and not a.get('observation_only'):
                rec.validate_live(a.get('sale_conditions_confirmed'), a.get('recharge', {}).get('enabled'))
            recognizers.append(rec)
        self.store = Store(path / 'ledger.sqlite3')
        from .game_identity import scopes, seed
        self.store.scopes = scopes(active)   # design 36: per-game-account state flags
        for a in active:
            seed(self.store, a)
            if a.get('identity'):
                logging.info('%s game identity %s (%s): own flags, World Arena results and profile',
                             a['id'], a['identity'], a.get('summoner_name'))
        self.notifier = Notifier(self.store, cfg.get('kakao', {}))
        if cfg.get('input_backend')=='mumu_direct':
            from rta_local.backend import make_devices as direct_devices
            devices=direct_devices(active,cfg,self.emergency)
        else:devices = make_devices(active, cfg, self.emergency)
        self.workers = [Worker(a, cfg, device, rec,
                               self.store, self.notifier, self.emergency, cfg['session_id'])
                        for a, rec, device in zip(active, recognizers, devices)]
        for w in self.workers:
            w.device.stop = w.stop
            w.challenge.manager=self
        from .daily_startup import DailyStartup
        self.daily_startup=DailyStartup(self)
        import os
        if os.environ.pop('SUMMONERS_PREPARE_NOW','')=='1':self.daily_startup.request()
        self.notifier.status_provider = lambda account: next((w.status() for w in self.workers if w.id == account), None)
        self.threads = []
        self.report_stop = threading.Event()
        self.report_lock = threading.RLock()
        self.report_interval = interval_minutes(cfg.get('report_interval_minutes', 15))
        self.next_report = time.monotonic() + self.report_interval * 60
        self.last_manual_report = float('-inf')
        self.image_bridge = None
        self.skill_server = None
        self.connector = None
        from .channel_events import ChannelEvents
        channel_cfg=cfg.get('channel_notifications',{})
        if channel_cfg.get('enabled') and channel_cfg.get('billing_approved'):
            self.notifier.channel_sender=ChannelEvents(channel_cfg,cfg.get('remote_control',{})).send
        remote=cfg.get('remote_control',{})
        if remote.get('enabled'):
            from .remote import RemoteCommands, SkillServer
            secret=vault().get_password(SERVICE,'remote_skill_secret') or ''
            commands=RemoteCommands(self,path/'remote.sqlite3')
            self.skill_server=SkillServer(commands,secret,remote.get('allowed_user_ids',[]),remote.get('bot_id'),remote.get('port',8791))
            from .connector import Connector
            self.connector = Connector(cfg, secret, self.skill_server)
        if cfg.get('kakao', {}).get('image_reports') and cfg['kakao'].get('javascript_key'):
            from .image_bridge import ImageBridge
            self.image_bridge = ImageBridge(cfg['kakao']['javascript_key'], cfg['kakao'].get('image_bridge_port', 8793))
            self.notifier.image_bridge = self.image_bridge

    def start(self):
        self.daily_startup.start()
        if self.image_bridge:
            try:
                self.image_bridge.start(open_browser=False)
            except OSError:
                logging.exception('Image upload bridge unavailable')
        self.notifier.start()
        if self.skill_server:self.skill_server.start()
        if self.connector:self.connector.start()
        for w in self.workers:
            t = threading.Thread(target=w.run, daemon=True, name=w.id)
            self.threads.append(t)
            t.start()
            w.challenge.restore()
        self.report_thread = threading.Thread(target=self.report_loop, daemon=True, name='progress-reports')
        self.report_thread.start()
        threading.Thread(target=self.own_stats_loop, daemon=True, name='wa-own-stats').start()
        threading.Thread(target=self.honor_loop, daemon=True, name='honor-medals').start()
        from . import hang_watch
        hang_watch.start(self)
        # 2026-12-09 v1.1.0: one watchdog gets any account out of a stall (design 37).
        from . import stall_recovery
        stall_recovery.start(self)
        # 2026-12-10 v1.4.0: diagnosis snapshot + alerts for holds that do not end (design 42).
        from . import stuck_watch
        stuck_watch.start(self)
        from . import log_archive
        log_archive.start(self, getattr(self, 'archived_days', []))
        from . import cpu_report
        cpu_report.start(self)
        # 2026-12-06 옥절 심판자3: opted-in accounts start World Arena once a day (swmanager/wa_daily_auto.py).
        from . import wa_daily_auto
        wa_daily_auto.start(self)
        # 2026-12-09 v1.3.0: slot 3 rotates 희옥 / 훈익 in the game (design 40).
        from . import identity_rotation
        identity_rotation.start(self)

    @property
    def honor(self):
        # User 2026-11-13: per-account World Arena honor medal ledger.
        if getattr(self, '_honor', None) is None:
            from .honor import HonorLedger
            self._honor = HonorLedger(self.cfg['data_dir'])
        return self._honor

    def honor_loop(self):
        time.sleep(60)
        while True:
            try:
                if self.honor.sync():
                    self.honor.export_xlsx()
            except Exception:
                logging.exception('honor medal ledger update failed')
            time.sleep(60)  # cached result rewards, including the last defeat, refresh within a minute

    def own_stats_loop(self):
        # 2026-11-13: World Arena picks/leaders learn from the last 7 days of
        # our own results (rta_local.meta_stats.refresh_own_stats), daily.
        time.sleep(120)
        while True:
            try:
                from rta_local.meta_stats import refresh_own_stats
                refresh_own_stats()
            except Exception:
                logging.exception('World Arena own stats refresh failed')
            time.sleep(3600)

    def save_report_interval(self, value):
        minutes = interval_minutes(value)
        with self.report_lock:
            path = Path(self.cfg['_config_path'])
            raw = json.loads(path.read_text(encoding='utf-8'))
            raw['report_interval_minutes'] = minutes
            tmp = path.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding='utf-8')
            tmp.replace(path)
            self.cfg['report_interval_minutes'] = self.report_interval = minutes
            self.next_report = time.monotonic() + minutes * 60

    def report_snapshot(self,refresh_missing=False):
        from .report_image import render_report
        import uuid
        if refresh_missing:
            for w in self.workers:
                if (w.last_image is None
                    or not getattr(w,'last_image_seen',None) or time.time()-w.last_image_seen>30):
                    w.capture_for_report()
        statuses=[w.status() for w in self.workers]
        # Reports must not wait for game input/OCR locks.
        images=[w.last_image.copy() if w.last_image is not None else None for w in self.workers]
        path=Path(self.cfg['data_dir'])/'reports'/(uuid.uuid4().hex+'.png')
        render_report(statuses,images,path)
        url=None
        if self.skill_server and self.connector and self.connector.online:
            url=self.skill_server.publish_image(path,self.connector.public_url(self.cfg['remote_control']))
        return statuses,path,url

    def channel_report(self):
        statuses,path,url=self.report_snapshot(refresh_missing=True)
        outputs=[]
        if url:outputs.append({'simpleImage':{'imageUrl':url,'altText':'전체 현황 · 계정별 현재 작업과 진행 상태'}})
        outputs.append({'simpleText':{'text':format_report(statuses)}})
        choices=[('새로고침','현황')]+[(w.id.removeprefix('account')+'번 관리',w.id.removeprefix('account')+'번 현황') for w in self.workers]+[('메뉴','메뉴')]
        return {'version':'2.0','template':{'outputs':outputs,'quickReplies':[
            {'label':label,'action':'message','messageText':text} for label,text in choices]}}

    def send_report(self, manual=False):
        with self.report_lock:
            if manual and time.monotonic()-self.last_manual_report<10:
                self.notifier.last_delivery='이미 보고를 요청했습니다 · 전송 결과를 기다려 주세요'
                return
            if manual:self.last_manual_report=time.monotonic()
            self.notifier.last_delivery='현황 보고서 만드는 중…'
            statuses=[w.status() for w in self.workers]
            path=url=None
            if self.cfg.get('kakao',{}).get('image_reports'):
                statuses,path,url=self.report_snapshot()
            data={'kind':'progress_report','text':format_report(statuses)}
            if self.cfg.get('kakao',{}).get('image_reports'):
                data['image_path']=str(path)
                if url:data['image_url']=url
            eid=self.store.event('all',data)
            self.notifier.last_delivery='채널 현황 갱신 중…'
            self.notifier.submit(eid,'all',data)

    def report_loop(self):
        while not self.report_stop.wait(1):
            try:
                with self.report_lock:
                    if time.monotonic() >= self.next_report:
                        self.send_report()
                        self.next_report = time.monotonic() + self.report_interval * 60
            except Exception:
                logging.exception('Progress report failed')

    def emergency_stop(self):
        from .control import emergency_stop
        emergency_stop(self)

    def resume_worker(self, worker):
        from .control import resume_worker
        resume_worker(self, worker)

    def close(self):
        self.daily_startup.stop.set()
        self.report_stop.set()
        if self.connector:self.connector.close()
        if self.skill_server:self.skill_server.close()
        # Let workers distinguish a normal shutdown from a saved user stop.
        for w in self.workers:
            w.stop.set()
            w.challenge.abort.set()
        self.emergency.set()
        for w in self.workers:
            if w.challenge.thread and w.challenge.thread.is_alive():w.challenge.thread.join(timeout=6)
        for t in self.threads:
            t.join(timeout=1)
        self.notifier.stop.set()
        if self.image_bridge:
            self.image_bridge.close()
        if hasattr(self, 'report_thread'):
            self.report_thread.join(timeout=2)
        # Running Windows input transactions must finish before another manager may start.
        for t in self.threads:
            if t.is_alive():
                t.join(timeout=15)
        self.process_lock.close()


def gui(manager):
    from .dashboard import Dashboard
    from .display_awake import display_awake
    # Keep desktop rendering available while this Windows capture manager runs.
    # This thread-scoped request is released on close; power settings stay intact.
    with display_awake(manager.cfg.get('input_backend') in ('windows','mumu_direct')):
        Dashboard(manager).run()



def main():
    parser = argparse.ArgumentParser(description='Independent MuMu account manager')
    parser.add_argument('--config', default='config.json')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('run')
    sub.add_parser('setup')
    sub.add_parser('diagnose')
    cap = sub.add_parser('capture')
    cap.add_argument('account')
    cap.add_argument('output')
    inspect = sub.add_parser('inspect')
    inspect.add_argument('image')
    inspect.add_argument('--profile', required=True)
    replay = sub.add_parser('replay')
    replay.add_argument('--profile', default='profiles/reference.json')
    replay.add_argument('--directory', default='reference')
    cal = sub.add_parser('calibrate')
    cal.add_argument('image')
    cal.add_argument('--profile', required=True)
    sub.add_parser('kakao-login')
    sub.add_parser('kakao-secret')
    sub.add_parser('kakao-test')
    sub.add_parser('operations')
    enrollment=sub.add_parser('enroll')
    enrollment.add_argument('account',choices=['account1','account2','account3'])
    enrollment.add_argument('title_regex', help='계정 MuMu 창 제목 정규식')
    sub.add_parser('windows-preflight')
    enrollment.add_argument('--confirm-sale-conditions',action='store_true')
    reconcile = sub.add_parser('reconcile')
    reconcile.add_argument('operation_id')
    reconcile.add_argument('--result', choices=['confirmed', 'cancelled'], required=True)
    args = parser.parse_args()
    if args.command == 'setup':
        from .windows_setup import setup
        setup(args.config)
        return
    if args.command in {'inspect', 'replay', 'calibrate'}:
        if args.command == 'calibrate':
            from .calibrate import calibrate
            calibrate(args.image, args.profile)
            return
        from PIL import Image
        rec = Recognizer(args.profile)
        files = [Path(args.image)] if args.command == 'inspect' else sorted(Path(args.directory).glob('*.jpg'))
        for file in files:
            with Image.open(file) as im:
                o = rec.recognize(im.convert('RGB'))
            print(json.dumps({'file': file.name, **o.__dict__}, ensure_ascii=False))
        return
    cfg = load_config(args.config)
    if args.command == 'enroll':
        from .windows_setup import enroll
        state=enroll(args.config,args.account,args.title_regex,args.confirm_sale_conditions)
        print('계정 연결·화면 검증 완료:',args.account,state,'관리자를 다시 실행해 주세요.')
    elif args.command == 'windows-preflight':
        print(json.dumps(inventory(cfg), ensure_ascii=False, indent=2))
    elif args.command == 'diagnose':
        result = {'host': platform.platform(), 'backend': cfg['input_backend'], 'accounts': {}}
        for a in cfg['accounts']:
            if a.get('enabled'):
                try:
                    if cfg['input_backend']=='mumu_direct':
                        from rta_local.backend import ManagerDevice
                        image=ManagerDevice(a,{**cfg,'mode':'observe'},threading.Event()).observe_passive()
                        output=Path(cfg['data_dir'])/'diagnostic'/a['id'];output.mkdir(parents=True,exist_ok=True)
                        image.save(output/'screen.png')
                        result['accounts'][a['id']]={'serial':a['serial'],'resolution':list(image.size),'input_sent':False}
                    else:result['accounts'][a['id']] = WindowsMouse(a, {**cfg['windows'], 'mode': 'observe'}).diagnose(Path(cfg['data_dir']) / 'diagnostic' / a['id'])
                except Exception as exc:
                    result['accounts'][a['id']] = {'error': type(exc).__name__}
        path = Path(cfg['data_dir']) / 'diagnostic.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.command == 'capture':
        a = next(a for a in cfg['accounts'] if a.get('enabled') and a['id'] == args.account)
        path = Path(args.output)
        path.parent.mkdir(parents=True, exist_ok=True)
        if cfg['input_backend']=='mumu_direct':
            from rta_local.backend import ManagerDevice
            ManagerDevice(a,{**cfg,'mode':'observe'},threading.Event()).observe_passive().save(path)
        else:WindowsMouse(a, {**cfg['windows'], 'mode': 'observe'}).capture().save(path)
        print(path)
    elif args.command == 'run':
        gui(Manager(cfg))
    elif args.command == 'kakao-secret':
        vault().set_password(SERVICE, 'client_secret', getpass.getpass('Kakao client secret: '))
        print('Saved to OS secure vault')
    elif args.command == 'kakao-login':
        Kakao(cfg['kakao']).login()
        print('Login saved securely')
    elif args.command == 'kakao-test':
        Kakao(cfg['kakao']).send('[서머너즈워] 연결 테스트 — 휴대폰 알림 수신 여부를 직접 확인해 주세요.')
        print('API success. Check your phone; delivery/notification is not yet verified.')
    else:
        # Never reconcile against a running worker process.
        Path(cfg['data_dir']).mkdir(parents=True, exist_ok=True)
        with ProcessLock(Path(cfg['data_dir']) / 'manager.lock'):
            store = Store(Path(cfg['data_dir']) / 'ledger.sqlite3')
            if args.command == 'reconcile':
                store.reconcile(args.operation_id, args.result)
                print('Recorded manual result')
            else:
                for a in cfg['accounts']:
                    if a.get('enabled'):
                        print(a['id'], store.unresolved(a['id']))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'Unable to continue: {exc if isinstance(exc, ValueError) else type(exc).__name__}')
        raise SystemExit(1)
