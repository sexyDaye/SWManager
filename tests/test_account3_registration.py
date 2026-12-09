import tempfile,unittest,time
from unittest.mock import Mock
from pathlib import Path
from types import SimpleNamespace
import test_safety as fixture
from swmanager.world_arena import Controller,MatchJournal
from swmanager.world_arena_live import WorldCycle
from swmanager.channel_tools import handle
from swmanager.channel_menu import actions,home,account_menu
from swmanager.reports import readable_summary


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w,self.device,self.rec=self.f.worker('account3')
        self.w.name='3번 계정';self.w.account['observation_only']=True
        self.w.cfg['world_arena_account']='account3'
    def test_observer_recognizes_but_does_not_start_sale_or_battle(self):
        from swmanager.vision import Observation
        self.rec.observation=Observation('finished',{'energy':'635'},{})
        self.w.tick(1);self.w.tick(2)
        self.assertEqual(self.w.state,'finished');self.assertIsNotNone(self.w.last_image)
        self.assertEqual(self.device.taps,[]);self.assertTrue(self.w.status()['observation_only'])
    def test_observer_rejects_remote_purchase_and_normal_battle(self):
        for action in ('purchase','restart','dungeon:dragon','arena'):
            with self.assertRaisesRegex(ValueError,'관찰 전용'):self.w.start_remote('cmd',action,lambda *v:None)
        self.assertEqual(self.device.taps,[])
    def test_account3_pause_and_resume_control_without_game_clicks(self):
        results=[]
        self.w.start_remote('pause','pause',lambda *v:results.append(v))
        self.assertTrue(self.w.paused.is_set());self.assertEqual(results[0][1],'succeeded')
        self.assertEqual(readable_summary(self.w.status())['badge'],'일시정지')
        self.w.resume();self.assertFalse(self.w.paused.is_set())
        self.assertTrue(self.w.account['observation_only']);self.assertEqual(self.device.taps,[])
    def test_account3_management_menu_routes_to_working_controls(self):
        commands=SimpleNamespace(manager=SimpleNamespace(cfg={'world_arena_account':'account3'},workers=[self.w]),worker=lambda a:self.w)
        reply=handle(commands,'owner','3번 관리 메뉴')
        self.assertEqual([a['messageText'] for a in actions(reply)[:3]],['3번 재개','3번 일시정지','3번 월드아레나 현황'])
    def test_enrolled_account3_has_normal_management_and_battle_menus(self):
        self.w.account['observation_only']=False
        commands=SimpleNamespace(manager=SimpleNamespace(cfg={'world_arena_account':'account3'},workers=[self.w]),worker=lambda a:self.w)
        manage=handle(commands,'owner','3번 관리 메뉴')
        self.assertEqual([a['messageText'] for a in actions(manage)[:3]],
                         ['3번 재개','3번 일시정지','3번 던전 재시작'])
        battle=handle(commands,'owner','3번 전투 메뉴')
        self.assertIn('3번 레이드 5단계 시작',[a['messageText'] for a in actions(battle)])
        card=account_menu(self.w)
        self.assertIn('3번 화면',[a['messageText'] for a in actions(card)])
        self.assertIn('3번 월드아레나 현황',[a['messageText'] for a in actions(card)])
    def test_enrolled_account3_runs_existing_sale_restart_workflow(self):
        from swmanager.vision import Observation
        self.w.account['observation_only']=False
        for now,state,facts in [(0,'finished',{'count':'30','total':'30'}),
                (1,'sell_select',{'targets':'1'}),(2,'sell_confirm',{'sale_confirmed':True}),
                (3,'sold',{}),(3.5,'sell_select',{'targets':'0'}),(3.8,'sold',{}),
                (4,'restart',{'repeat':'30'}),(5,'running',{})]:
            self.rec.observation=Observation(state,facts,{'verified':True})
            self.w.tick(now);self.w.tick(now+.1)
        self.assertEqual(len(self.device.taps),7)
        self.assertEqual(self.f.store.unresolved('account3'),[])
        self.assertFalse(self.w.status()['observation_only'])
    def test_full_control_account3_lobby_does_not_trigger_dungeon_recovery(self):
        self.w.account['observation_only']=False
        self.w.world_cycle=SimpleNamespace(active=False,
            observe_preflight=Mock(return_value={'stage':'lobby','wings':29}),task={'enabled':False})
        self.w.tick(1);self.w.tick(20)
        self.assertEqual(self.w.state,'world_arena_lobby')
        self.assertFalse(self.w.paused.is_set());self.assertFalse(self.device.taps)
        self.assertIsNone(self.w.remote_ticket)
    def test_full_control_account3_preflight_does_not_hide_normal_battle(self):
        from swmanager.vision import Observation
        self.w.account['observation_only']=False
        self.w.world_cycle=SimpleNamespace(active=False,observe_preflight=Mock(return_value=None),task={})
        self.rec.observation=Observation('finished',{'count':'30','total':'30'},{})
        self.w.tick(1);self.w.tick(2)
        self.assertEqual(self.w.last_action,'open_sell')
    def test_rta_preparation_does_not_launch_other_automatic_activities(self):
        from swmanager.vision import Observation
        self.w.account['observation_only']=False
        self.w.world_cycle=SimpleNamespace(active=False,observe_preflight=Mock(return_value=None),task={'preparing':True,'preparing_until':time.time()+180})
        self.rec.observation=Observation('dungeon_home',{'red_energy':1125,'wings':10},{})
        self.w.tick(1);self.w.tick(2)
        self.assertFalse(self.device.taps);self.assertFalse(self.w.activity.active)
        self.assertFalse(self.w.dimension_cycle.active);self.assertEqual(self.w.state,'world_arena_preparing')
    def test_observer_does_not_raise_game_over_manager_window(self):
        self.device.observe_passive=Mock(return_value=self.device.capture())
        self.device.observe=Mock(side_effect=AssertionError('observer must not reveal/focus game'))
        self.w.tick(1)
        self.device.observe_passive.assert_called_once()
        self.device.observe.assert_not_called()
    def test_explicit_screen_request_captures_once_without_game_input(self):
        self.assertIsNone(self.w.last_image)
        image=self.device.capture();self.device.capture=Mock(return_value=image)
        self.assertTrue(self.w.capture_for_report())
        self.device.capture.assert_called_once()
        self.assertIsNotNone(self.w.last_image_seen);self.assertIsNone(self.w.last_seen)
        self.assertEqual(self.device.taps,[])
    def test_first_channel_screen_request_can_publish_without_cached_frame(self):
        manager=SimpleNamespace(cfg={'world_arena_account':'account3','data_dir':self.f.temp.name,
            'remote_control':{'public_url':'https://example.test'}},workers=[self.w],
            connector=SimpleNamespace(online=True),skill_server=SimpleNamespace(publish_image=lambda p,u:u+'/image.png'))
        commands=SimpleNamespace(manager=manager,worker=lambda a:self.w)
        reply=handle(commands,'owner','3번 화면')
        self.assertIn('simpleImage',reply['template']['outputs'][0])
        self.assertIn('3번 계정',reply['template']['outputs'][1]['simpleText']['text'])
        self.assertEqual(self.device.taps,[])
    def test_full_report_refreshes_missing_third_image(self):
        from swmanager.app import Manager
        manager=SimpleNamespace(workers=[self.w],cfg={'data_dir':self.f.temp.name},skill_server=None,connector=None)
        statuses,path,url=Manager.report_snapshot(manager,refresh_missing=True)
        self.assertIsNotNone(self.w.last_image);self.assertTrue(path.exists());self.assertIsNone(url)
        self.assertEqual(statuses[0]['id'],'account3');self.assertFalse(self.device.taps)
    def test_full_report_refreshes_normal_accounts_too(self):
        from swmanager.app import Manager
        other=self.f.w
        self.assertFalse(other.account.get('observation_only'))
        manager=SimpleNamespace(workers=[other,self.w],cfg={'data_dir':self.f.temp.name},skill_server=None,connector=None)
        Manager.report_snapshot(manager,refresh_missing=True)
        self.assertIsNotNone(other.last_image);self.assertIsNotNone(self.w.last_image)
        self.assertFalse(other.device.taps);self.assertFalse(self.device.taps)
    def test_camera_request_is_allowed_on_active_world_arena_account(self):
        self.w.world_cycle=SimpleNamespace(active=True)
        self.assertTrue(self.w.capture_for_report());self.assertFalse(self.device.taps)
    def test_priority_observation_cannot_acknowledge_financial_operation(self):
        oid=self.f.store.begin(self.w.id,'purchase','session',90,2,180)
        self.w.operation=oid
        self.device.observe_passive=Mock(return_value=self.device.capture())
        self.rec.recognize=Mock(side_effect=AssertionError('full OCR is not needed for passive camera'))
        self.assertTrue(self.w.observe_during_priority())
        self.assertEqual(self.f.store.unresolved(self.w.id)[0][0],oid)
        self.assertIsNotNone(self.w.last_image_seen);self.assertFalse(self.device.taps)
    def test_cached_third_image_survives_restart_without_claiming_fresh_recognition(self):
        self.w.capture_for_report()
        account=dict(self.w.account)
        restored=fixture.Worker(account,self.w.cfg,fixture.FakeADB(),fixture.FakeRecognizer(),self.f.store,self.f.notifier,self.f.emergency,'persistent-session')
        self.assertIsNotNone(restored.last_image);self.assertIsNotNone(restored.last_image_seen)
        self.assertIsNone(restored.last_seen)
    def test_observer_display_is_explicit(self):
        c=readable_summary(self.w.status())
        self.assertEqual(c['badge'],'관찰 중');self.assertIn('관찰 전용',c['detail'])
    def test_halted_score_remains_visible_without_a_new_live_frame(self):
        s=self.w.status();s['world_arena']={'phase':'halted','remaining':29,'summary':{'played':1,'wins':0,'losses':1,'draws':0}}
        c=readable_summary(s)
        self.assertEqual(c['badge'],'검증 중단');self.assertIn('0승',c['headline']);self.assertIn('1패',c['headline'])
        self.assertIn('29 / 30',c['resources'])
    def test_account3_controller_cannot_queue_another_account(self):
        c=Controller('account3',list('abcdefghij'),allowed_account='account3')
        self.assertTrue(c.budget.can_queue('account3',30));self.assertFalse(c.budget.can_queue('account1',30))
        with self.assertRaises(ValueError):Controller('account1',list('abcdefghij'),allowed_account='account3')
    def test_journal_keeps_account3_results_separate_from_account1(self):
        with tempfile.TemporaryDirectory() as d:
            j=MatchJournal(Path(d)/'rta.db')
            j.record('one','account1','day','defeat',30,29)
            j.record('three','account3','day','victory',30,29)
            self.assertEqual(j.summary('day','account3')['wins'],1)
            self.assertEqual(j.summary('day','account3')['losses'],0)
            j.db.close()
    def test_channel_1_and_2_cannot_dispatch_world_arena(self):
        manager=SimpleNamespace(cfg={'world_arena_account':'account3'})
        commands=SimpleNamespace(manager=manager,worker=lambda a:self.fail('must not dispatch another account'))
        for n in ('1','2'):
            reply=handle(commands,'owner',n+'번 월레나 시작')
            self.assertIn('3번',str(reply));self.assertEqual(len(actions(reply)),1)
    def test_third_account_is_a_primary_home_button(self):
        reply=home([SimpleNamespace(id='account'+str(n)) for n in (1,2,3)])
        buttons=reply['template']['outputs'][0]['textCard']['buttons']
        self.assertEqual([b['messageText'] for b in buttons],['1번 현황','2번 현황','3번 현황'])
    def test_account3_has_control_entries_on_main_card(self):
        buttons=account_menu(self.w)['template']['outputs'][0]['textCard']['buttons']
        self.assertEqual([b['messageText'] for b in buttons],['3번 전투 메뉴','3번 관리 메뉴','3번 월드아레나 현황'])
    def test_channel3_validation_without_adapter_does_not_queue(self):
        cycle=object.__new__(WorldCycle);cycle.w=self.w;cycle.runtime=None;cycle.adapter=None;cycle.task={}
        self.w.world_cycle=cycle
        commands=SimpleNamespace(manager=SimpleNamespace(cfg={'world_arena_account':'account3'}),worker=lambda a:self.w)
        reply=handle(commands,'owner','3번 월드아레나 검증')
        self.assertIn('자동 매칭을 차단',str(reply));self.assertFalse(cycle.task.get('enabled'))
        self.assertEqual(self.device.taps,[])


if __name__=='__main__':unittest.main()
