import unittest
from pathlib import Path
from PIL import Image,ImageDraw
from swmanager.vision import Recognizer
from swmanager.dungeons import transition
from tests import test_safety

ROOT=Path(__file__).resolve().parents[1]

class YellowReturn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=Recognizer(ROOT/'profiles/account1.json')
        cls.im=Image.open(ROOT/'qa-native/yellow-return-20261019/native-home.png').convert('RGB')

    def test_live_timer_facility_multiple_sizes_returns_to_dragon(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        f.w.remote_ticket={'action':'dungeon:dragon','phase':'requested','initial':True}
        for width in (self.im.width,1000,1280,1920):
            o=self.r.recognize(self.im.resize((width,round(width*562/1000))))
            self.assertEqual(o.state,'dungeon_home');p=o.facts.get('facility_button')
            self.assertIsNotNone(p,width);self.assertTrue(515<=p[0]<=585 and 375<=p[1]<=440,(width,p))
            self.assertFalse(o.facts.get('dungeon_complete'));self.assertFalse(o.facts.get('exploration_complete'))
            self.assertEqual(transition(f.w,o)[0],'select_battle_facility')

    def test_countdown_digits_do_not_control_facility_identity(self):
        for text in ('00:01','08:00','99:99'):
            im=self.im.resize((1000,562));d=ImageDraw.Draw(im)
            d.rectangle((518,328,590,343),fill=(35,30,25));d.text((520,328),text,fill='white')
            self.assertIsNotNone(self.r.arena.locate_repeat_facility(im),text)

    def test_badge_and_facility_must_both_exist(self):
        for box in ((528,290,580,330),(491,353,607,441)):
            im=self.im.resize((1000,562));ImageDraw.Draw(im).rectangle(box,fill='black')
            self.assertIsNone(self.r.arena.locate_repeat_facility(im),box)

    def test_rune_inspection_only_offers_close_when_all_three_anchors_match(self):
        raw=Image.open(ROOT/'qa-native/yellow-return-20261019/rune-inspection.png').convert('RGB')
        for width in (1000,1280,1920):
            o=self.r.recognize(raw.resize((width,round(width*.562))))
            self.assertEqual(o.state,'dungeon_promotion');self.assertEqual(o.facts.get('overlay'),'rune_inspection')
            self.assertEqual(o.facts['close_xy'],[500,520])
        for box in ([461,26,541,64],[831,33,873,78],[440,505,559,540]):
            im=raw.copy();ImageDraw.Draw(im).rectangle(box,fill='black')
            self.assertNotEqual(self.r.navigation.facts(im,promotion_only=True).get('overlay'),'rune_inspection')
