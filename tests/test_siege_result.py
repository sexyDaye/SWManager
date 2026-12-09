import unittest
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from swmanager.vision import Recognizer,Observation
from tests import test_safety

ROOT=Path(__file__).resolve().parents[1]

class SiegeResult(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=Recognizer(ROOT/'profiles/account2.json')
        cls.raw=Image.open(ROOT/'qa-native/siege-result-20261019/result.png').convert('RGB')

    def test_original_at_multiple_window_sizes(self):
        for width in (800,1000,1244,1280,1920):
            o=self.r.recognize(self.raw.resize((width,round(width*.562)),Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'dungeon_promotion');self.assertEqual(o.facts['overlay'],'siege_result')
            self.assertEqual(o.facts['close_xy'],[500,245])

    def test_first_second_third_rank_banner_and_amount_variations_are_not_fixed(self):
        font=ImageFont.truetype('C:/Windows/Fonts/malgunbd.ttf',20)
        for rank,banner in ((1,'VICTORY'),(2,'DEFEATED'),(3,'DEFEATED')):
            im=self.raw.resize((1000,562),Image.Resampling.LANCZOS);d=ImageDraw.Draw(im)
            d.rectangle((469,282,484,306),fill=(25,20,15));d.text((470,280),str(rank),font=font,fill='white')
            d.rectangle((250,215,700,272),fill=(25,20,15));d.text((420,230),banner,font=font,fill='yellow')
            for box in ((385,365,482,392),(452,431,499,455),(631,431,681,455)):d.rectangle(box,fill=(25,20,15))
            self.assertEqual(self.r.navigation.facts(im,promotion_only=True).get('overlay'),'siege_result',rank)

    def test_all_four_static_anchors_required(self):
        for key in ('siege_result_prefix','siege_result_suffix','siege_result_guild_label','siege_result_crystal_label'):
            im=self.raw.resize((1000,562),Image.Resampling.LANCZOS)
            ImageDraw.Draw(im).rectangle(self.r.navigation.specs[key]['roi'],fill='black')
            self.assertNotEqual(self.r.navigation.facts(im,promotion_only=True).get('overlay'),'siege_result',key)

    def test_close_retains_dungeon_transition_and_no_transaction_is_created(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups);w=f.w
        w.rec.observation=Observation('dungeon_promotion',{'close_verified':True,'close_xy':[500,245],'overlay':'siege_result'}, {})
        w.expected={'finished_no_sale'};w.deadline=20;w.last_action='cancel_sell'
        w.tick(0);w.tick(.1)
        self.assertEqual(len(f.adb.taps),1);self.assertEqual(w.expected,{'finished_no_sale'})
        self.assertEqual(w.last_action,'cancel_sell');self.assertFalse(f.store.unresolved(w.id))

    def test_attack_defeat_popup_requires_banner_phrase_and_score_icon(self):
        raw=Image.open(ROOT/'qa-native/raid-energy-20261023/siege-attack-defeat.png').convert('RGB')
        for width in (1000,1250,1920):
            im=raw.resize((width,round(width*.562)),Image.Resampling.LANCZOS)
            o=self.r.recognize(im)
            self.assertEqual(o.facts.get('overlay'),'siege_attack_result')
        for key in ('siege_attack_defeat_banner','siege_attack_defeat_text','siege_attack_score_icon'):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS)
            ImageDraw.Draw(im).rectangle(self.r.navigation.specs[key]['roi'],fill='black')
            self.assertNotEqual(self.r.navigation.facts(im,promotion_only=True).get('overlay'),'siege_attack_result')
