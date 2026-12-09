import copy,json,tempfile,threading,time,unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from swmanager.daily_startup import DailyStartup,due,load_settings,KST
from swmanager.mumu_launcher import MuMuLauncher,LaunchError

ROOT=Path(__file__).resolve().parents[1]
PACKAGE='com.com2us.smon.normal.freefull.google.kr.android.common'

class MemoryStore:
    def __init__(self):self.values={};self.pending={}
    def flag(self,a,k,*v):
        if v:self.values[a,k]=copy.deepcopy(v[0])
        return copy.deepcopy(self.values.get((a,k)))
    def unresolved(self,a):return self.pending.get(a,[])

class DailyStartupTests(unittest.TestCase):
    def setUp(self):
        self.desktop=patch('swmanager.daily_startup.desktop_ready',return_value=True);self.desktop.start();self.addCleanup(self.desktop.stop)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        (self.root/'profiles').mkdir()
        self.settings=json.loads((ROOT/'profiles/daily-startup.json').read_text(encoding='utf8'))
        self.settings['prepare_while_paused']=False
        (self.root/'profiles/daily-startup.json').write_text(json.dumps(self.settings),encoding='utf8')
        self.store=MemoryStore();self.workers=[]
        for i,name in enumerate(('다에','옥절','희옥'),1):
            w=SimpleNamespace(id=f'account{i}',name=name,account={'id':f'account{i}','summoner_name':name},
              store=self.store,stop=threading.Event(),paused=threading.Event(),control=threading.RLock(),
              operation=None,reason='',device=SimpleNamespace(connected=False),last_image=None,
              frame={},state='waiting',streak=0,last_image_seen=0,world_cycle=SimpleNamespace(active=False))
            w.resume=lambda worker=w:worker.paused.clear();self.workers.append(w)
        self.cfg={'_config_path':str(self.root/'manager-config.json'),'data_dir':str(self.root),
                  'adb_executable':'adb.exe','accounts':[w.account for w in self.workers],'stable_frames':2}
        self.manager=SimpleNamespace(cfg=self.cfg,workers=self.workers,emergency=threading.Event())
        self.launcher=Mock();self.service=DailyStartup(self.manager,launcher=self.launcher)

    def test_korean_daily_window_and_midnight(self):
        for text,expected in [('2026-11-17T07:59:59+09:00',False),('2026-11-17T08:00:00+09:00',True),
                              ('2026-11-17T11:59:59+09:00',True),('2026-11-17T12:00:00+09:00',False),
                              ('2026-11-17T23:00:00+00:00',True),('2026-11-17T00:00:00+09:00',False)]:
            self.assertEqual(due(self.settings,datetime.fromisoformat(text)),expected,text)
        self.assertFalse(due({**self.settings,'enabled':False},datetime(2026,11,17,8,tzinfo=KST)))

    def test_every_accounts_manual_stop_preserved_even_on_explicit_prepare(self):
        for w in self.workers:self.store.flag(w.id,'manual_pause','global_emergency_stop')
        self.service.request();self.service.scan(datetime(2026,11,17,8,tzinfo=KST))
        for w in self.workers:
            self.assertEqual(w.daily_startup['phase'],'blocked')
            self.assertEqual(self.store.flag(w.id,'manual_pause'),'global_emergency_stop')
        self.launcher.prepare_android.assert_not_called()

    def test_emergency_marker_and_unresolved_purchase_block_each_account(self):
        marker=self.root/'STOP';marker.write_text('stop')
        for w in self.workers:self.assertIn('긴급정지',self.service.blocked(w))
        marker.unlink()
        for w in self.workers:
            self.store.pending[w.id]=[('purchase','purchase','uncertain')]
            self.service.prepare(w,'2026-11-17');self.assertEqual(w.daily_startup['phase'],'blocked')
        self.launcher.open_game.assert_not_called()

    def test_per_account_failure_does_not_block_other_two(self):
        self.launcher.prepare_android.side_effect=[LaunchError('단말 실패'),None,None]
        for w in self.workers:self.service.prepare(w,'2026-11-17')
        self.assertEqual([w.daily_startup['phase'] for w in self.workers],['failed','game_wait','game_wait'])
        self.assertEqual(self.launcher.open_game.call_count,2)
        self.assertTrue(all(not w.boot_preparing for w in self.workers))

    def test_connected_game_is_not_restarted_and_needs_verified_screen(self):
        for w in self.workers:
            w.device.connected=True;w.last_image=object()
            self.service.prepare(w,'2026-11-17')
            self.assertEqual(w.daily_startup['phase'],'game_wait')
            w.state='macro_test';w.frame={'state':w.state};w.last_image_seen=time.time();w.streak=2
            self.service.refresh(w);self.assertEqual(w.daily_startup['phase'],'game_wait')
            w.state='dungeon_home';w.frame={'state':w.state}
            self.service.refresh(w);self.assertEqual(w.daily_startup['phase'],'managed')
        self.launcher.prepare_android.assert_not_called()

    def test_stop_arriving_after_android_prevents_game_launch(self):
        w=self.workers[0]
        self.launcher.prepare_android.side_effect=lambda *args:self.store.flag(w.id,'manual_pause','user_pause')
        self.service.prepare(w,'2026-11-17')
        self.launcher.open_game.assert_not_called();self.assertFalse(w.boot_preparing)

    def test_reboot_rechecks_same_day_previous_success(self):
        for w in self.workers:self.store.flag(w.id,'daily_startup',{'day':'2026-11-17','phase':'managed'})
        service=DailyStartup(self.manager,launcher=self.launcher)
        self.assertTrue(all(w.daily_startup['phase']=='scheduled' for w in self.workers))

    def test_new_day_attempts_reset_and_retry_never_repeats_world_request(self):
        for w in self.workers:
            w.daily_startup={'phase':'failed','attempt':3,'day':'2026-11-16'}
            w.world_cycle=Mock(active=False)
            self.service.prepare(w,'2026-11-17')
            self.assertEqual(w.daily_startup['attempt'],1)
            w.world_cycle.request_batch_start.assert_not_called()

    def test_frame_age_and_stability_are_required_for_managed(self):
        w=self.workers[0];self.service.prepare(w,'2026-11-17')
        w.last_image=object();w.state='running';w.frame={'state':'running'};w.streak=2;w.last_image_seen=time.time()-30
        self.service.refresh(w);self.assertEqual(w.daily_startup['phase'],'game_wait')
        w.last_image_seen=time.time();w.streak=1
        self.service.refresh(w);self.assertEqual(w.daily_startup['phase'],'game_wait')

    def test_duplicate_daily_trigger_reuses_current_managed_run(self):
        for w in self.workers:w.daily_startup={'day':'2026-11-17','phase':'managed'}
        self.service.scan(datetime(2026,11,17,8,tzinfo=KST))
        self.assertEqual(self.service.busy,set());self.launcher.prepare_android.assert_not_called()

    def test_unknown_target_and_invalid_timeout_are_rejected(self):
        for key,value in [('accounts',['account1','account4']),('android_ready_timeout_seconds',0)]:
            (self.root/'profiles/daily-startup.json').write_text(json.dumps({**self.settings,key:value}),encoding='utf8')
            with self.assertRaises(ValueError):load_settings(self.cfg)

    def test_locked_windows_prevents_launch_without_unlocking(self):
        with patch('swmanager.daily_startup.desktop_ready',return_value=False):
            for w in self.workers:self.assertEqual(self.service.blocked(w),'Windows 잠금 해제 대기')
        self.launcher.prepare_android.assert_not_called()

    def test_existing_manager_lock_prevents_duplicate_gui_start(self):
        from tools.daily_startup import manager_running
        from swmanager.lock import ProcessLock
        self.assertFalse(manager_running(self.cfg))
        with ProcessLock(self.root/'manager.lock'):self.assertTrue(manager_running(self.cfg))

    def test_remote_prepare_and_menu_keep_manual_stop(self):
        from swmanager.channel_tools import handle
        for w in self.workers:self.store.flag(w.id,'manual_pause','global_emergency_stop')
        self.manager.daily_startup=self.service
        commands=SimpleNamespace(manager=self.manager)
        result=handle(commands,'owner','자동 시작 준비')
        self.assertIn('template',result)
        self.service.scan(datetime(2026,11,17,8,tzinfo=KST))
        self.launcher.open_game.assert_not_called()
        self.assertTrue(all(self.store.flag(w.id,'manual_pause') for w in self.workers))

class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);p=Path(self.temp.name)
        self.vm=p/'MuMuPlayerGlobal-12.0-2/configs/vm_config.json';self.vm.parent.mkdir(parents=True)
        self.vm.write_text(json.dumps({'vm':{'nat':{'port_forward':{'adb':{'host_port':16448}}}}}))
        self.account={'id':'account3','vm_config':str(self.vm),'serial':'127.0.0.1:16448'}
        self.calls=[];self.pid=False;self.foreground=False
        def run(args,**kwargs):
            self.calls.append(args)
            if 'list' in args and 'packages' in args:out='package:'+PACKAGE
            elif 'resolve-activity' in args:out=PACKAGE+'/com.test.Main'
            elif 'pidof' in args:return SimpleNamespace(returncode=0 if self.pid else 1,stdout=b'100' if self.pid else b'')
            elif 'dumpsys' in args:out='mResumedActivity: '+PACKAGE if self.foreground else 'mResumedActivity: app.lawnchair'
            else:out='Status: ok'
            return SimpleNamespace(returncode=0,stdout=out.encode())
        self.launcher=MuMuLauncher({'adb_executable':'adb.exe'},{'mumu_cli':'mumu-cli.exe','packages':{}},run=run)

    def test_wrong_serial_never_uses_any_device(self):
        with self.assertRaises(LaunchError):self.launcher.open_game({**self.account,'serial':'127.0.0.1:16384'},lambda:True,Mock())
        self.assertFalse(self.calls)

    def test_cold_game_pidof_one_launches_resolved_activity_for_bound_device(self):
        self.launcher.open_game(self.account,lambda:True,Mock())
        starts=[a for a in self.calls if 'start' in a]
        self.assertEqual(len(starts),1);self.assertEqual(starts[0][1:3],['-s','127.0.0.1:16448'])
        self.assertIn(PACKAGE+'/com.test.Main',starts[0]);self.assertNotIn('force-stop',str(self.calls))

    def test_foreground_running_game_never_relaunched(self):
        self.pid=self.foreground=True
        self.launcher.open_game(self.account,lambda:True,Mock())
        self.assertFalse(any('start' in a for a in self.calls))

    def test_stopped_game_prepare_does_not_send_start(self):
        with self.assertRaises(LaunchError):self.launcher.open_game(self.account,lambda:False,Mock())
        self.assertFalse(any('start' in a for a in self.calls))

    def test_wrong_configured_package_cannot_launch_another_game(self):
        self.launcher.settings['packages']={'account3':'com.other.game'}
        with self.assertRaises(LaunchError):self.launcher.open_game(self.account,lambda:True,Mock())
        self.assertFalse(any('start' in a for a in self.calls))
