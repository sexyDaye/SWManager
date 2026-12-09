import unittest
from types import SimpleNamespace
from unittest.mock import Mock
import test_safety as fixture
from swmanager.vision import Observation
from swmanager.channel_menu import account_menu,actions

class ExclusiveTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w,self.device,self.rec=self.f.worker('account3')
        self.w.account['activity_mode']='world_arena_only'
    def test_normal_screens_never_run_old_jobs(self):
        for state,facts in [('finished',{'count':'30','total':'30'}),('dungeon_home',{'energy':1125,'wings':10}),('sell_confirm',{'sale_confirmed':True})]:
            self.rec.observation=Observation(state,facts,{})
            self.w.tick(1);self.w.tick(2)
        self.assertFalse(self.device.taps)
        self.assertEqual(self.w.state,'world_arena_waiting')
    def test_remote_normal_actions_rejected(self):
        for action in ('purchase','restart','dungeon:dragon','arena','dimension:all','tower:normal'):
            with self.assertRaisesRegex(ValueError,'월드아레나 전용'):self.w.start_remote('id',action,Mock())
        self.assertFalse(self.device.taps)
    def test_paused_recovery_never_resumes_old_job(self):
        self.w.pause('unknown_screen_persisted');self.w.check_recovery(100)
        self.assertTrue(self.w.paused.is_set());self.assertFalse(self.device.taps)
    def test_active_rta_still_receives_frames(self):
        cycle=SimpleNamespace(active=True,tick=Mock(return_value=True))
        self.w.world_cycle=cycle;self.w.tick(1)
        cycle.tick.assert_called_once()
        self.assertIsNotNone(self.w.last_image)
    def test_other_account_remains_normal(self):
        self.f.screen('finished',{'count':'30','total':'30'})
        self.assertEqual(len(self.f.adb.taps),1)
    def test_menu_offers_rta_not_dungeon(self):
        texts=[a['messageText'] for a in actions(account_menu(self.w))]
        self.assertIn('3번 월드아레나 현황',texts)
        self.assertNotIn('3번 전투 메뉴',texts)
    def test_status_exposes_exclusive_mode_while_paused(self):
        self.w.pause('user_pause')
        self.assertEqual(self.w.status()['activity_mode'],'world_arena_only')
