import unittest,time
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer,Observation
from swmanager.reports import readable_summary
from tests import test_safety

ROOT=Path(__file__).resolve().parents[1]

class ExternalBattleTests(unittest.TestCase):
    def test_skill_event_is_close_only_and_needs_all_three_anchors(self):
        im=Image.open(ROOT/'qa-native/world-claim-20261021/skill-event.png').convert('RGB')
        r=Recognizer(ROOT/'profiles/account1.json')
        for size in (im.size,(1000,562),(1920,1080)):
            o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'dungeon_promotion',size)
            self.assertEqual(o.facts.get('overlay'),'skill_event',size)
            self.assertEqual(o.facts['close_xy'],[962,58])
        for name in ('skill_event_title','skill_event_prompt','skill_event_close'):
            bad=im.resize((1000,562),Image.Resampling.LANCZOS)
            bad.paste((0,0,0),tuple(r.navigation.specs[name]['roi']))
            self.assertNotEqual(r.recognize(bad).facts.get('overlay'),'skill_event',name)

    def test_skill_event_recovery_preserves_manual_pause_and_unsent_transactions(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.exploration_cycle.begin();w.pause('exploration_screen_unverified')
        o=Observation('dungeon_promotion',{'close_verified':True,'overlay':'skill_event','close_xy':[962,58]}, {})
        f.rec.observation=o
        w.store.flag(w.id,'manual_pause',True)
        self.assertFalse(w.exploration_cycle.recover(o));w.store.flag(w.id,'manual_pause',False)
        w.exploration_cycle.task['start_sent']=True
        self.assertFalse(w.exploration_cycle.recover(o));w.exploration_cycle.task.pop('start_sent')
        self.assertTrue(w.exploration_cycle.recover(o));self.assertFalse(w.paused.is_set())
        self.assertEqual(f.adb.taps,[])

    def test_actual_chaos_title_at_multiple_sizes(self):
        im=Image.open(ROOT/'qa-native/world-claim-20261021/chaos-running.png').convert('RGB')
        for account in (1,2):
            r=Recognizer(ROOT/f'profiles/account{account}.json')
            for size in (im.size,(1000,562),(1280,720),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'running',size)
                self.assertEqual(o.facts.get('battle_name'),'레이드 · 혼돈의 마수 5단계',size)
                self.assertIs(o.facts.get('battle_supported'),True)
                self.assertEqual(o.facts.get('dungeon'),'raid')

    def test_partial_title_does_not_identify_chaos(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        im=Image.open(ROOT/'qa-native/world-claim-20261021/chaos-running.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        for box in ((230,60,330,92),(328,60,400,92)):
            bad=im.copy();bad.paste((0,0,0),box)
            self.assertEqual(r.navigation.battle_context(bad),{})
        dragon=Image.open(ROOT/'profiles/templates/arena/home_running.png').convert('RGB')
        self.assertEqual(r.navigation.battle_context(dragon),{})

    def test_external_running_cannot_recharge_or_let_another_mode_take_over(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        f.w.exploration_cycle.begin()
        f.screen('running',{'energy':'1','battle_name':'혼돈의 마수 5단계','battle_supported':False})
        self.assertEqual(f.adb.taps,[])
        self.assertFalse(f.store.unresolved(f.w.id))

    def test_external_finished_cannot_sell_or_restart(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        f.screen('finished',{'energy':'1','battle_name':'혼돈의 마수 5단계','battle_supported':False})
        self.assertEqual(f.adb.taps,[])
        self.assertEqual(f.w.reason,'external_battle_complete')

    def test_actual_title_overrides_saved_dragon_in_shared_ui(self):
        now=time.time()
        s=dict(id='account2',state='running',dungeon='dragon',last_seen=now,
            progress={'count':4,'total':30,'updated':now},
            observed_activity={'state':'running','facts':{'battle_name':'혼돈의 마수 5단계','battle_supported':False}})
        c=readable_summary(s,now)
        self.assertEqual(c['title'],'혼돈의 마수 5단계')
        self.assertNotIn('용던',str(c))
