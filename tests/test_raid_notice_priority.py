import unittest
from pathlib import Path
from unittest.mock import Mock
from PIL import Image,ImageDraw
from swmanager.vision import Recognizer,Observation
import test_safety as fixture
ROOT=Path(__file__).resolve().parents[1]
class RaidNoticePriority(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.r=Recognizer(ROOT/'profiles/account1.json')
    def test_modal_beats_background_preparation_on_both_live_frames(self):
        for name in ('raid-notice-20261024','raid-energy-20261023'):
            raw=Image.open(ROOT/f'qa-native/{name}/notice.png').convert('RGB')
            for width in (1000,1250,1920):
                o=self.r.recognize(raw.resize((width,round(width*.562)),Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'dungeon_energy_notice')
                self.assertEqual(o.facts['arena_xy'],[740,154])
    def test_clear_preparation_stays_preparation(self):
        raw=Image.open(ROOT/'qa-native/raid-20261022/preparation-30.png')
        self.assertEqual(self.r.recognize(raw).state,'restart')
    def test_notice_requires_body_shop_and_close(self):
        raw=Image.open(ROOT/'qa-native/raid-notice-20261024/notice.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        for key in ('energy_notice_text','energy_notice_shop','energy_notice_close'):
            im=raw.copy();ImageDraw.Draw(im).rectangle(self.r.raid.specs[key]['roi'],fill='black')
            self.assertNotEqual(self.r.raid.facts(im).get('state'),'dungeon_energy_notice')
    def test_notice_clears_expired_start_expectation_before_timeout(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups);w=f.w
        w.expected={'running'};w.deadline=0;w.rec.observation=Observation('dungeon_energy_notice',{'arena_action':'close_energy_notice','arena_xy':[740,154]}, {})
        w.arena_cycle.tap=Mock(return_value=True)
        w.tick(10)
        self.assertIsNone(w.expected)
        self.assertTrue(w.arena_cycle.energy_return)
        self.assertFalse(w.paused.is_set())
