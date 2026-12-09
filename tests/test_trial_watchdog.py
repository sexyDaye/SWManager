import unittest
from pathlib import Path
from PIL import Image
import test_safety as fixture
from swmanager.vision import Recognizer,Observation

ROOT=Path(__file__).resolve().parents[1]

class TrialWatchdogTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.captures=[]
        def capture(kind):
            self.captures.append(kind);return self.f.adb.capture()
        self.f.adb.observe=lambda:capture('active')
        self.f.adb.observe_passive=lambda:capture('passive')

    def test_unknown_pause_refreshes_periodically_then_verified_defeat_recovers(self):
        self.w.pause('tower_unknown_screen');self.w.next_recovery_check=1
        self.f.rec.observation=Observation('unknown',{},{} )
        self.w.tick(1);self.w.tick(2)
        self.assertEqual(self.captures,['active']);self.assertTrue(self.w.paused.is_set())
        self.f.rec.observation=Observation('tower_defeat',{'failure_verified':True,'retry_xy':[301,305]},{} )
        self.w.tick(61);self.assertTrue(self.w.paused.is_set())
        self.w.tick(62);self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.f.adb.taps,[])

    def test_manual_pause_and_unresolved_purchase_never_reveal_or_resume(self):
        self.w.pause('user_pause');self.w.reason='tower_unknown_screen';self.w.next_recovery_check=1
        self.f.rec.observation=Observation('tower_battle',{'floor':80},{} )
        self.w.tick(1);self.w.tick(2)
        self.assertEqual(self.captures,['passive']);self.assertTrue(self.w.paused.is_set())
        self.w.store.flag(self.w.id,'manual_pause',False)
        self.w.store.begin(self.w.id,'purchase','session',90,1,90)
        self.w.next_recovery_check=3;self.w.tick(3);self.w.tick(4)
        self.assertNotIn('active',self.captures);self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.f.adb.taps,[])

    def test_reward_budget_recovers_only_verified_new_summary_stage(self):
        self.w.pause('tower_reward_unverified');self.w.next_recovery_check=1
        self.f.rec.observation=Observation('tower_result',{'cleared_floor':90,'mode':'hard'},{} )
        self.w.tick(1);self.w.tick(2)
        self.assertTrue(self.w.paused.is_set())
        self.f.rec.observation=Observation('tower_summary',{'next_available':True,'trial_title_verified':True,'mode':'hard','cleared_floor':90},{} )
        self.w.tick(61);self.w.tick(62)
        self.assertFalse(self.w.paused.is_set());self.assertEqual(self.f.adb.taps,[])

    def test_exhausted_summary_budget_stays_paused(self):
        self.w.store.flag(self.w.id,'tower_task',{'batch_end':90,'reward_attempts':{'tower_summary:90':3}})
        self.w.pause('tower_reward_unverified');self.w.next_recovery_check=1
        self.f.rec.observation=Observation('tower_summary',{'next_available':True,'trial_title_verified':True,'mode':'hard','cleared_floor':90},{} )
        self.w.tick(1);self.w.tick(2)
        self.assertTrue(self.w.paused.is_set());self.assertEqual(self.f.adb.taps,[])

    def test_actual_boss80_defeat_and_hard100_completion(self):
        r=Recognizer(ROOT/'profiles/account1.json')
        cases=[('battle_final_single','tower_battle','floor',100),('summary_hard_90_live','tower_summary','cleared_floor',90),('defeated_hard_80_live','tower_defeat','failed_floor',80),
               ('victory_hard_100_user','tower_result','cleared_floor',100),
               ('battle_boss_80','tower_battle','floor',80),('battle_boss_100','tower_battle','floor',100)]
        for name,state,key,value in cases:
            im=Image.open(ROOT/'profiles/templates/tower'/f'{name}.png').convert('RGB')
            for size in (im.size,(1280,720),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,state,(name,size,o.facts))
                self.assertEqual(o.facts.get(key),value,(name,size,o.facts))
                if state=='tower_defeat':self.assertNotIn('cleared_floor',o.facts)

if __name__=='__main__':unittest.main()
