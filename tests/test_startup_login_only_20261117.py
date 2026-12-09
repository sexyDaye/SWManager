import itertools,json,tempfile,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PIL import Image
from swmanager.startup import StartupVision
from swmanager.startup_login import run,screen
from swmanager.mumu_launcher import LaunchError
import test_daily_startup_20261117 as fixture

ROOT=Path(__file__).resolve().parents[1]

class LoginAuthorization(unittest.TestCase):
    def setUp(self):
        self.base=fixture.DailyStartupTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.s=self.base.service;self.s.settings['prepare_while_paused']=True
        self.base.manager.emergency.set()
        for w in self.base.workers:
            w.store.flag(w.id,'manual_pause','global_emergency_stop');w.paused.set();w.reason='global_emergency_stop'

    def test_all_three_accounts_login_without_resume_or_stop_release(self):
        with patch('swmanager.startup_login.run') as login:
            for w in self.base.workers:
                self.s.prepare(w,'2026-11-17')
                self.assertEqual(w.daily_startup['phase'],'ready_paused')
                self.assertEqual(w.store.flag(w.id,'manual_pause'),'global_emergency_stop')
                self.assertTrue(w.paused.is_set());self.assertFalse(w.boot_preparing)
            self.assertEqual(login.call_count,3)
        self.assertTrue(self.base.manager.emergency.is_set())

    def test_new_emergency_button_cancels_existing_login_permit(self):
        for w in self.base.workers:
            guard=self.s.login_guard(w);self.assertTrue(guard())
            self.base.manager.emergency_generation=getattr(self.base.manager,'emergency_generation',0)+1
            self.assertFalse(guard())

    def test_new_stop_marker_and_user_control_change_cancel_permit(self):
        w=self.base.workers[0];guard=self.s.login_guard(w)
        (self.base.root/'STOP').write_text('new F8')
        self.assertFalse(guard());(self.base.root/'STOP').unlink()
        guard=self.s.login_guard(w);w.store.flag(w.id,'manual_pause','user_pause')
        self.assertFalse(guard())

    def test_unresolved_transaction_still_blocks_login_for_every_account(self):
        for w in self.base.workers:
            w.store.pending[w.id]=[('purchase','purchase','uncertain')]
            self.s.prepare(w,'2026-11-17');self.assertEqual(w.daily_startup['phase'],'blocked')
        self.base.launcher.prepare_android.assert_not_called()

    def test_pressing_stop_during_android_blocks_login_and_does_not_retry(self):
        w=self.base.workers[0]
        self.base.launcher.prepare_android.side_effect=lambda *args:w.boot_login_cancel.set()
        with patch('swmanager.startup_login.run') as login:
            self.s.prepare(w,'2026-11-17');login.assert_not_called()
        self.assertEqual(w.daily_startup['phase'],'cancelled')

class LoginRoute(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.home=Image.new('RGB',(1000,562),'red')
        self.frames=[Image.open(ROOT/'qa-native/startup-20261028'/name).convert('RGB').resize((1000,562))
                     for name in ('notice-checked.png','title.png','mail-two.png')]+[self.home]
        self.index=0;self.taps=[]
        self.transport=SimpleNamespace(connect=lambda:None,capture=lambda:self.frames[self.index],tap=self.tap)
        self.stop=SimpleNamespace(wait=lambda seconds:False)
        self.w=SimpleNamespace(id='account1',account={'id':'account1'},control=threading.RLock(),
              history=[],daily_startup={'run_id':'test'},rec=SimpleNamespace(startup=StartupVision(ROOT/'profiles'),
              navigation=SimpleNamespace(facts=lambda image:{'state':'dungeon_home','menu':'basic'} if image is self.home else {})))
        self.cfg={'data_dir':self.temp.name}

    def tap(self,xy):self.taps.append(xy);self.index+=1

    def test_saved_ad_title_mail_sequence_stops_at_home_without_battle_click(self):
        counter=itertools.count()
        with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
            run(self.w,self.cfg,lambda:True,Mock(),self.stop,transport=self.transport)
        self.assertEqual(self.taps,[(756,440),(500,480),(904,84)])
        self.assertEqual(self.w.state,'dungeon_home')
        self.assertTrue((Path(self.temp.name)/'startup-login-evidence/account1/test/ready.png').exists())

    def test_unrecognized_screen_never_authorizes_purchase_or_other_input(self):
        self.w.rec.startup.facts=lambda image:{'state':'startup_unknown','startup_action':'confirm_purchase','startup_xy':[500,300]}
        counter=itertools.count()
        with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
            with self.assertRaises(LaunchError):run(self.w,self.cfg,lambda:True,Mock(),self.stop,transport=self.transport)
        self.assertEqual(self.taps,[])

    def test_many_consecutive_ads_and_repeated_mail_do_not_have_three_close_limit(self):
        ad=self.frames[0];title=self.frames[1];mail=self.frames[2]
        self.frames=[ad.copy() for _ in range(7)]+[title]+[mail.copy() for _ in range(5)]+[self.home]
        counter=itertools.count()
        with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
            run(self.w,self.cfg,lambda:True,Mock(),self.stop,transport=self.transport)
        self.assertEqual(self.taps.count((756,440)),7)
        self.assertEqual(self.taps.count((904,84)),5)
        self.assertEqual(self.w.state,'dungeon_home')

    def test_permission_removed_before_input_sends_no_touch(self):
        with self.assertRaises(LaunchError):run(self.w,self.cfg,lambda:False,Mock(),self.stop,transport=self.transport)
        self.assertEqual(self.taps,[])

    def test_changed_fresh_screen_is_not_clicked(self):
        black=Image.new('RGB',(1000,562));frames=iter([self.frames[0],self.frames[0],black])
        self.transport.capture=lambda:next(frames,black)
        permission=iter([True]*9+[False]*10)
        counter=itertools.count()
        with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
            with self.assertRaises(LaunchError):run(self.w,self.cfg,lambda:next(permission,False),Mock(),self.stop,transport=self.transport)
        self.assertEqual(self.taps,[])

    def test_existing_arena_result_is_returned_to_management_without_login_touch(self):
        self.w.rec.startup.facts=lambda image:{}
        self.w.rec.navigation.facts=lambda image:{}
        self.w.rec.recognize=lambda image:SimpleNamespace(state='arena_victory')
        counter=itertools.count()
        with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
            run(self.w,self.cfg,lambda:True,Mock(),self.stop,transport=self.transport)
        self.assertEqual(self.taps,[]);self.assertEqual(self.w.state,'arena_victory')

    def test_existing_shop_is_only_observed_and_returned_to_transaction_owner(self):
        self.w.rec.startup.facts=lambda image:{};self.w.rec.navigation.facts=lambda image:{}
        self.w.rec.recognize=lambda image:SimpleNamespace(state='shop')
        counter=itertools.count()
        with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
            run(self.w,self.cfg,lambda:True,Mock(),self.stop,transport=self.transport)
        self.assertEqual(self.taps,[]);self.assertEqual(self.w.state,'shop')

    def test_existing_map_and_world_boss_routes_return_without_any_login_input(self):
        self.w.rec.startup.facts=lambda image:{};self.w.rec.navigation.facts=lambda image:{}
        for state in ('dungeon_map','dungeon_world','dungeon_list','dungeon_return','wb_lobby','wb_team','wb_result'):
            with self.subTest(state=state):
                self.w.rec.recognize=lambda image:SimpleNamespace(state=state)
                counter=itertools.count()
                with patch('swmanager.startup_login.time.monotonic',side_effect=lambda:next(counter)):
                    run(self.w,self.cfg,lambda:True,Mock(),self.stop,transport=self.transport)
                self.assertEqual(self.taps,[]);self.assertEqual(self.w.state,state)
