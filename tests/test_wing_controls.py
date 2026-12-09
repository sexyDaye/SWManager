import time
import unittest
from unittest.mock import patch
import test_safety as fixture
from swmanager.vision import Observation
from swmanager.remote import parse_command
from swmanager.channel_menu import home, account_menu
from swmanager.channel_tools import handle
from swmanager.reports import format_report, wings_text
from swmanager.reports import arena_activity, progress_text, status_text
from swmanager.remote import RemoteCommands
from types import SimpleNamespace
from pathlib import Path

class WingControls(unittest.TestCase):
    def test_arena_activity_replaces_dungeon_count_in_text_and_image(self):
        for state,label in [('arena_choice','아레나 진입 중'),('arena_preparation','아레나 전투 준비 중'),('arena_rivals','라이벌 선택 중'),('arena_battle','아레나 전투 중')]:
            s={'state':state,'arena_phase':'drain','paused':False,'progress':{'count':30,'total':30,'updated':time.time()}}
            self.assertEqual(arena_activity(s),label);self.assertEqual(progress_text(s),label)
            self.assertEqual(status_text(s),label)
        self.assertEqual(arena_activity({'state':'dungeon_home','arena_phase':'return'}),'던전 복귀 중')
        self.assertIn('중단',arena_activity({'state':'arena_choice','paused':True}))

    def test_interrupted_cycle_reconciles_verified_dungeon_without_replaying_start(self):
        self.a.set_phase('drain');self.a.pending_start=True;self.a.auto_clicked=True
        self.a.prebattle_wings=1;self.a.started_at=100
        self.a.tick(Observation('finished',{},{}),2000)
        self.assertEqual(self.a.phase,'');self.assertEqual(self.a.started_at,0)
        self.assertFalse(self.a.pending_start);self.assertEqual(self.f.adb.taps,[])
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.a.next_probe,2600)

    def test_each_cycle_gets_its_own_timeout(self):
        self.a.set_phase('drain');self.a.started_at=100
        self.a.set_phase('');self.a.set_phase('probe')
        self.a.tick(Observation('unknown',{},{}),2000)
        self.assertEqual(self.a.started_at,2000)
        self.assertFalse(self.w.paused.is_set())

    def test_other_energy_dialog_only_closes_then_uses_audited_dragon_change(self):
        self.w.rec.validate_live=lambda *args:None
        o=Observation('dungeon_other_energy_notice',{'arena_xy':[740,154]},{});self.w.rec.observation=o
        self.a.tick(o,100)
        self.assertEqual(self.w.last_action,'close_other_energy_notice')
        self.w.streak=2
        self.a.tick(Observation('finished',{'energy':'54'},{}),102)
        self.assertEqual(self.w.remote_ticket['action'],'dungeon:dragon')
        self.assertEqual(self.w.plan(Observation('finished',{'energy':'54'},{}))[0],'open_sell')
        self.assertEqual(len(self.f.adb.taps),1)

    def test_dimension_list_returns_through_verified_world_tab(self):
        self.w.cfg['auto_initial_dragon']=True
        o=Observation('dungeon_dimension_world',{'arena_xy':[715,130]},{});self.w.rec.observation=o
        self.a.tick(o,100)
        self.assertEqual(self.w.last_action,'select_world_tab')
        self.assertEqual(len(self.f.adb.taps),1)
        self.w.rec.observation=Observation('unknown',{},{});self.w.streak=2
        self.a.tick(o,102);self.assertEqual(len(self.f.adb.taps),1)
    def test_world_close_parks_pointer_once_without_extra_game_click(self):
        from unittest.mock import Mock
        self.w.device.park_pointer=Mock(return_value=True)
        self.a.energy_return=True
        o=Observation('dungeon_world',{},{});self.w.rec.observation=o
        self.a.tick(o,100)
        self.w.device.park_pointer.assert_called_once_with()
        self.assertEqual(self.w.last_action,'close_repeat_world')
        self.assertEqual(len(self.f.adb.taps),1)

    def test_passive_stopped_observation_updates_wings_without_input(self):
        for reason in ('user_pause','emergency_stop','Insufficient crystals'):
            self.w.pause(reason)
            self.w.emergency.set()
            self.w.store.flag(self.w.id,'dungeon_change_pending','dragon')
            self.w.next_recovery_check=0
            self.w.rec.observation=Observation('dungeon_home',{'wings':0},{})
            with patch('swmanager.arena.time.time',return_value=12345):
                self.w.check_recovery(100)
            self.assertEqual(self.a.wings_snapshot,{'count':0,'updated':12345})
            self.assertTrue(self.w.paused.is_set());self.assertTrue(self.w.emergency.is_set())
            self.assertEqual(self.f.adb.taps,[])
            self.w.emergency.clear()

    def test_unreadable_wings_preserve_timestamp_and_probe_deadline(self):
        self.a.next_probe=654
        self.a.record_wings({'wings':3})
        original=dict(self.a.wings_snapshot)
        for value in (None,'4',True,-1,1000):
            self.a.record_wings({'wings':value})
            self.assertEqual(self.a.wings_snapshot,original)
        self.assertEqual(self.a.next_probe,654)

    def test_report_explicitly_marks_ten_minute_stale_wings(self):
        with patch('swmanager.reports.time.time',return_value=20000):
            self.assertIn('갱신 지연 11분',wings_text({'wings':0,'wings_updated':19340}))
            self.assertIn('확인값',wings_text({'wings':3,'wings_updated':19400}))
            report=format_report([dict(self.w.status(),wings=0,wings_updated=10000)])
            self.assertIn('갱신 지연',report)

    def test_selected_home_reads_wings_at_multiple_resolutions(self):
        from swmanager.vision import Recognizer
        from PIL import Image
        root=Path(__file__).resolve().parents[1]
        r=Recognizer(root/'profiles/account1.json')
        im=Image.open(root/'profiles/templates/arena/home_wings_refresh.png').convert('RGB')
        for size in ((1000,562),(1280,720),(1920,1080)):
            o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'dungeon_home')
            self.assertEqual(o.facts.get('wings'),0,size)
        wait=Image.open(root/'profiles/templates/arena/home_wings_wait.png').convert('RGB')
        for size in ((1000,562),(1280,720),(1920,1080)):
            self.assertEqual(r.recognize(wait.resize(size,Image.Resampling.LANCZOS)).facts.get('wings'),1,size)
        cursor=Image.open(root/'profiles/templates/arena/home_wings_cursor.png').convert('RGB')
        self.assertNotIn('wings',r.recognize(cursor).facts)
        # Independent positive home recognition still permits read-only resource
        # telemetry when a selected facility has changed the arena menu anchors.
        with patch.object(r.arena,'facts',return_value={}),patch.object(r.navigation,'facts',return_value={'state':'dungeon_home'}):
            self.assertEqual(r.recognize(im).facts.get('wings'),0)
        with patch.object(r.arena,'read_wings',side_effect=[2,3]):
            self.assertIsNone(r.arena.read_home_wings(im,im.resize((1000,562))))

    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.w.cfg['arena_rivals_enabled']=True
        self.a=self.w.arena_cycle;self.w.streak=2

    def test_threshold_boundaries(self):
        for n in (None,False,True,'10',-1,0,1,4):self.assertFalse(self.a.should_drain(n))
        for n in (5,6,9,10,25):self.assertTrue(self.a.should_drain(n))
        self.a.request={}
        for n in (1,4,5,10):self.assertTrue(self.a.should_drain(n))
        self.assertFalse(self.a.should_drain(0))

    def test_ten_minutes_survives_restart(self):
        with patch('swmanager.arena.time.time',return_value=10000),patch('swmanager.arena.time.monotonic',return_value=50):
            self.a.schedule_probe(50)
            self.assertEqual(self.a.next_probe,650)
            from swmanager.arena import ArenaCycle
            self.assertEqual(ArenaCycle(self.w).next_probe,650)
        self.w.rec.observation=Observation('running',{},{});self.w.streak=2
        self.a.tick(self.w.rec.observation,649)
        self.assertEqual(self.f.adb.taps,[])
        self.a.tick(self.w.rec.observation,650)
        self.assertEqual(self.a.phase,'probe')

    def test_manual_admission_and_stop(self):
        results=[];self.w.rec.observation=Observation('running',{},{});self.a.next_probe=1e20
        self.w.start_remote('manual','arena',lambda *args:results.append(args))
        with self.assertRaises(ValueError):self.w.start_remote('duplicate','arena',lambda *a:None)
        self.a.tick(self.w.rec.observation,time.monotonic())
        self.assertEqual(self.a.phase,'probe')
        self.w.pause('user_pause')
        self.assertEqual(results[0][1],'failed');self.assertIsNone(self.a.request)
        self.a.set_phase('')
        with self.assertRaises(ValueError):self.w.start_remote('stopped','arena',lambda *a:None)

    def test_completion_requires_dungeon_after_home(self):
        results=[];self.w.store.flag(self.w.id,'dungeon','dragon')
        self.a.request={'id':'manual','callback':lambda *args:results.append(args),'expires':1e20}
        self.a.set_phase('return')
        self.a.tick(Observation('dungeon_home',{'arena_layout':'arena_home_basic','wings':0},{}),100)
        self.assertFalse(results)
        self.a.tick(Observation('running',{},{}),102)
        self.assertFalse(results) # target return is checked before completion
        self.a.tick(Observation('running',{},{}),104)
        self.assertEqual(results[0][1],'succeeded')
        self.assertEqual(self.a.wings_snapshot['count'],0)

    def test_unknown_read_keeps_verified_snapshot(self):
        self.a.next_probe=1e20
        self.a.tick(Observation('dungeon_home',{'arena_layout':'arena_home_basic','wings':5},{}),100)
        self.a.tick(Observation('running',{},{}),101)
        self.assertEqual(self.w.status()['wings'],5)
        self.assertIn('5개',wings_text(self.w.status()))
        self.assertTrue(self.w.status()['wings_updated'])

    def test_three_account_commands_and_menus_and_full_report(self):
        for n in (1,2,3):self.assertEqual(parse_command(f'{n}번 날개소모'),(f'account{n}','arena'))
        self.assertIn('1번 현황',str(home()))
        self.assertIn('전투 메뉴',str(account_menu(self.w)))
        class Commands:manager=None
        menu=handle(Commands(),'owner','날개소모 메뉴')
        for n in (1,2,3):self.assertIn(f'{n}번 날개소모',str(menu))
        statuses=[dict(self.w.status(),id=f'account{n}',name=f'{n}번 계정',wings=n,wings_updated=time.time()) for n in (1,2,3)]
        report=format_report(statuses)
        for n in (1,2,3):self.assertIn(f'날개 {n}개',report)
        self.assertIn('전체 현황',report)
        self.assertEqual(wings_text({'wings':None}),'날개 확인 중')

    def test_channel_queue_deduplicates_and_absent_account_rejected(self):
        self.w.id='account1';self.w.account['id']='account1'
        manager=SimpleNamespace(workers=[self.w],emergency=self.w.emergency,store=self.w.store,notifier=self.w.notifier)
        c=RemoteCommands(manager,Path(self.f.temp.name)/'wing-remote.db');self.addCleanup(c.db.close)
        self.w.rec.observation=Observation('running',{},{});self.a.next_probe=1e20
        self.assertIn('접수',str(c.handle('owner','1번 날개소모')))
        self.assertIn('중복 실행하지',str(c.handle('owner','1번 날개소모')))
        with self.assertRaises(ValueError):c.handle('owner','3번 날개소모')
        with patch.object(c.stop,'wait',side_effect=[False,True]):c.run()
        self.assertEqual(c.db.execute('SELECT action,status FROM commands').fetchall(),[('arena','running')])
        self.assertEqual(self.f.adb.taps,[])
        self.assertTrue(self.a.request)

    def test_probe_without_arena_preserves_other_dungeon(self):
        self.w.store.flag(self.w.id,'dungeon','giant');self.a.set_phase('probe')
        self.a.tick(Observation('dungeon_home',{'arena_layout':'arena_home_basic','wings':6},{}),100)
        self.a.tick(Observation('running',{},{}),102)
        self.assertIsNone(self.w.remote_ticket)
        self.assertFalse(self.w.store.flag(self.w.id,'arena_return_dragon'))

    def test_report_image_contains_three_accounts(self):
        from swmanager.report_image import render_report
        from PIL import Image
        statuses=[dict(self.w.status(),id=f'account{n}',name=f'{n}번 계정',wings=n,wings_updated=time.time()) for n in (1,2,3)]
        path=render_report(statuses,[],Path(self.f.temp.name)/'report.png')
        with Image.open(path) as image:
            self.assertEqual(image.width,900);self.assertGreaterEqual(image.height,900)

    def test_energy_result_closes_without_repeat_or_purchase(self):
        self.w.crystal_blocked=True
        o=Observation('dungeon_energy_result',{'arena_xy':[934,80]},{});self.w.rec.observation=o
        self.assertFalse(self.a.tick(o,100))
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(len(self.f.adb.taps),0)

    def test_resource_pause_manual_request_can_use_independent_wings(self):
        self.w.pause('Insufficient crystals');self.w.rec.observation=Observation('dungeon_home',{},{} )
        self.w.start_remote('manual','arena',lambda *args:None)
        self.assertFalse(self.w.paused.is_set());self.assertTrue(self.a.request)

    def test_energy_notice_return_from_preparation_and_map(self):
        self.a.energy_return=True;self.w.crystal_blocked=True
        self.w.rec.profile['size']=[1000,562]
        self.w.rec.profile['actions'].update(cancel_preparation=[868,510],return_home_map=[35,30])
        for state,t,action in [('restart',100,'cancel_preparation'),('dungeon_map',102,'return_home_map')]:
            o=Observation(state,{},{});self.w.rec.observation=o;self.w.streak=2
            self.a.tick(o,t);self.assertEqual(self.w.last_action,action)
        self.a.tick(Observation('dungeon_home',{},{}),104)
        # 2026-11-09: no funds -> energy hold (Arena drain continues), not a pause; no extra input.
        self.assertFalse(self.w.paused.is_set());self.assertTrue(self.a.energy_hold);self.assertEqual(len(self.f.adb.taps),2)
