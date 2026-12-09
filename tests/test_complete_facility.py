import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer,Observation
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]
class CompleteFacilityTests(unittest.TestCase):
    def test_account2_actual_complete_after_window_resampling(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        raw=Image.open(ROOT/'qa-native/complete-recovery/account2-before.png').convert('RGB')
        for size in (raw.size,(1000,562),(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertTrue(o.facts.get('dungeon_complete'),(size,o.facts))
            self.assertLessEqual(max(abs(a-b) for a,b in zip(o.facts['facility_button'],[632,179])),4)
        # The real new case still requires both independent visual anchors.
        for box in ((595,168,670,192),(605,134,655,169)):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS)
            im.paste((30,50,20),box)
            self.assertFalse(r.recognize(im).facts.get('dungeon_complete'),box)

    def test_actual_complete_and_independent_word_and_swords(self):
        r=Recognizer(ROOT/'profiles/account1.json')
        raw=Image.open(ROOT/'profiles/templates/arena/home_complete_account1_20261016.png').convert('RGB')
        for size in (raw.size,(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertTrue(o.facts.get('dungeon_complete'))
            self.assertLessEqual(max(abs(a-b) for a,b in zip(o.facts['facility_button'],[691,372])),3)
        for name in ('home_complete_live_20261016','home_complete_return_20261016','home_complete_priority_20261016'):
            self.assertTrue(r.recognize(Image.open(ROOT/'profiles/templates/arena'/f'{name}.png').convert('RGB')).facts.get('dungeon_complete'),name)
        for box in ((650,361,737,387),(660,320,723,360)):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS);im.paste((30,50,20),box)
            self.assertFalse(r.recognize(im).facts.get('dungeon_complete'))
        for name in ('home_progress_28_20261016','home_repeat_active'):
            self.assertFalse(r.recognize(Image.open(ROOT/'profiles/templates/arena'/f'{name}.png').convert('RGB')).facts.get('dungeon_complete'))

    def test_timed_out_initial_return_recovers_only_on_confirmed_complete(self):
        for verified,manual,operation in ((True,False,False),(False,False,False),(True,True,False),(True,False,True)):
            f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
            w=f.w;w.cfg['auto_initial_dragon']=True;w.remote_ticket=None
            w.pause('remote_command_timeout');w.next_recovery_check=0
            if manual:w.store.flag(w.id,'manual_pause','user_pause')
            if operation:w.operation='tracked'
            w.rec.observation=Observation('dungeon_home',{'dungeon_complete':verified,'facility_button':[691,372] if verified else None}, {})
            w.check_recovery(0);w.check_recovery(1)
            self.assertEqual(w.paused.is_set(),not (verified and not manual and not operation))
            self.assertEqual(f.adb.taps,[])
