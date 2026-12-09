import unittest,threading
from pathlib import Path
from types import SimpleNamespace
from PIL import Image
from swmanager.world_arena_live import WorldVision,WorldCycle
from swmanager.vision import Recognizer
ROOT=Path(__file__).resolve().parents[1]
class LiveVisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.v=WorldVision(ROOT/'profiles',Recognizer(ROOT/'profiles/account1.json').energy_bank)
    def facts(self,name):return self.v.facts(Image.open(ROOT/'qa-native/world-arena-20261030'/f'{name}.png'),True)
    def test_lobby_wings(self):self.assertEqual(self.facts('lobby')['wings'],30)
    def test_account3_lobby_wings_are_separate_from_normal_ten_wings(self):
        f=self.v.facts(Image.open(ROOT/'qa-native/account3-20261030/world-home.png'))
        self.assertEqual((f['stage'],f['wings']),('lobby',30))
    def test_pick(self):self.assertEqual(self.facts('pick-first')['stage'],'pick')
    def test_wait_no_input(self):self.assertEqual(self.facts('opponent-pick'),{'stage':'wait'})
    def test_result_separate(self):self.assertEqual(self.facts('defeat')['result'],'defeat')
    def test_turn(self):self.assertEqual(self.facts('turn-cooldown')['stage'],'turn')
    def test_unknown_has_no_coordinates(self):self.assertNotIn('xy',self.v.facts(Image.new('RGB',(1000,562))))
    def test_account3_support_notice_is_not_a_draft_or_turn(self):
        f=self.v.facts(Image.open(ROOT/'qa-native/account3-20261030/support-roster-notice.png'),True)
        self.assertEqual(f['stage'],'support_notice')
    def test_account3_engraving_warning_never_authorizes_start(self):
        f=self.v.facts(Image.open(ROOT/'qa-native/account3-20261030/engraving-warning.png'),True)
        self.assertEqual(f['stage'],'engraving_warning');self.assertNotIn('xy',f)
    def test_other_account_inactive(self):
        c=object.__new__(WorldCycle);c.w=SimpleNamespace(id='account2');c.task={'enabled':True,'live_verified':True};self.assertFalse(c.active)
    def test_emergency_no_capture(self):
        c=object.__new__(WorldCycle);c.task={'enabled':True,'live_verified':True,'runtime_revision':2};c.runtime=object();c.adapter=object();e=threading.Event();e.set()
        c.w=SimpleNamespace(id='account1',cfg={'mode':'live'},paused=threading.Event(),emergency=e)
        self.assertTrue(c.tick(None,1))

    def test_unvalidated_pilot_cannot_queue(self):
        c=object.__new__(WorldCycle);c.w=SimpleNamespace(id='account1');c.task={'enabled':True}
        self.assertFalse(c.active)

    def test_old_pilot_flags_cannot_enable_unbound_runtime(self):
        c=object.__new__(WorldCycle);c.w=SimpleNamespace(id='account1')
        c.task={'enabled':True,'live_verified':True,'runtime_revision':2}
        self.assertFalse(c.active)
