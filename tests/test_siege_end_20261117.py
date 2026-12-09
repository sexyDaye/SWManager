import copy,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from PIL import Image
import test_safety as fixture
from swmanager.siege_overlay import handle
from swmanager.vision import Observation,Recognizer

ROOT=Path(__file__).resolve().parents[1]

def notice(page,kind='siege_attack_result'):
    return dict(state='dungeon_promotion',overlay=kind,overlay_page=page,close_verified=True,close_xy=[500,245])

class SequentialEndNotices(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.scene={}

    def account(self,n):
        w,adb,rec=self.f.worker('account'+str(n));self.scene={}
        rec.navigation=SimpleNamespace(facts=lambda *a,**k:dict(self.scene))
        w.expected={'finished_no_sale'};w.deadline=99;w.progress={'count':12,'total':30}
        w.device.capture=Mock(return_value=Image.new('RGB',(1000,562)))
        return w,adb,rec

    def tick(self,w,at):
        with patch('swmanager.siege_overlay.time.time',return_value=at):return handle(w,w.device.capture(),at)

    def test_three_accounts_follow_successive_end_pages_then_stop_at_home(self):
        for n in (1,2,3):
            w,adb,rec=self.account(n);original=copy.deepcopy(w.progress)
            self.scene=notice('siege_end_victory');self.tick(w,1000)
            self.scene=notice('siege_end_rewards','siege_result');self.tick(w,1001)
            self.scene=notice('siege_end_defeat');self.tick(w,1002)
            self.assertEqual(len(adb.taps),3);self.assertFalse(w.paused.is_set())
            self.scene={};rec.observation=Observation('dungeon_home',{'energy':300},{})
            self.assertFalse(self.tick(w,1003));self.assertFalse(self.tick(w,1004))
            self.assertEqual(len(adb.taps),3);self.assertEqual(w.store.flag(w.id,'siege_overlay_ack'),{})
            self.assertEqual(w.progress,original);self.assertEqual(w.deadline,99)
            self.assertEqual(w.expected,{'finished_no_sale'})
            self.assertTrue(any(event=='siege_home_verified' for _,event in w.history))

    def test_same_result_can_need_second_click_but_fast_and_unlimited_clicks_are_blocked(self):
        for n in (1,2,3):
            w,adb,_=self.account(n);self.scene=notice('siege_end_victory')
            for at in (1000,1000.2,1002,1004,1006):self.tick(w,at)
            self.assertEqual(len(adb.taps),3);self.assertFalse(w.paused.is_set())
            self.tick(w,1021)
            self.assertTrue(w.paused.is_set());self.assertEqual(len(adb.taps),3)

    def test_new_stage_is_not_stuck_behind_prior_stage_deadline(self):
        w,adb,_=self.account(1)
        self.scene=notice('siege_end_victory');self.tick(w,1000)
        self.scene=notice('siege_end_rewards','siege_result');self.tick(w,1021)
        self.assertEqual(len(adb.taps),2);self.assertFalse(w.paused.is_set())

    def test_changed_fresh_page_never_uses_old_pages_click(self):
        for n in (1,2,3):
            w,adb,rec=self.account(n)
            rec.navigation.facts=Mock(side_effect=[notice('siege_end_victory'),notice('siege_end_defeat')])
            self.tick(w,1000);self.assertEqual(adb.taps,[])

    def test_manual_emergency_and_unresolved_purchase_do_not_click(self):
        for kind in ('manual','emergency','purchase'):
            w,adb,_=self.account(kind);self.scene=notice('siege_end_victory')
            if kind=='manual':w.store.flag(w.id,'manual_pause',True)
            elif kind=='emergency':w.emergency.set()
            else:w.operation='existing-purchase'
            self.tick(w,1000);self.assertEqual(adb.taps,[])
            w.emergency.clear()

    def test_end_notice_is_processed_before_active_world_and_boss_loops(self):
        for n in (1,2,3):
            w,adb,_=self.account(n);self.scene=notice('siege_end_victory')
            w.world_cycle=Mock(active=True)
            w.world_boss.task={'enabled':True}
            w.world_boss.tick=Mock(side_effect=AssertionError('Boss must yield to end notice'))
            w.tick(1000)
            self.assertEqual(len(adb.taps),1);w.world_cycle.tick.assert_not_called()

class NativeNotices(unittest.TestCase):
    def test_existing_victory_and_end_reward_screens_all_profiles_and_sizes(self):
        cases=[(ROOT/'qa-native/siege-end-20261117/siege-victory.png','siege_end_victory'),
               (ROOT/'evidence/siege-20261103/game-defeat.png','siege_end_rewards')]
        for n in (1,2,3):
            r=Recognizer(ROOT/f'profiles/account{n}.json')
            for path,page in cases:
                with Image.open(path) as raw:
                    for size in ((1000,562),(1280,720),(1920,1080)):
                        facts=r.navigation.facts(raw.convert('RGB').resize(size,Image.Resampling.LANCZOS),promotion_only=True)
                        self.assertEqual(facts.get('overlay_page'),page,(n,path,size))

if __name__=='__main__':unittest.main()
