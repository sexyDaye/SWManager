import unittest
from pathlib import Path
from PIL import Image,ImageDraw
from swmanager.vision import Recognizer,Observation
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]
class StartSpeed(unittest.TestCase):
    def image(self,account='account1'):
        return Image.open(ROOT/f'qa-native/tower-all-20261115/{account}-darena-prep-delay-20261116.png').convert('RGB')
    def test_clean_title_and_any_chat_shading_start_without_waiting_for_banner(self):
        for account in ('account1','account2','account3'):
            r=Recognizer(ROOT/f'profiles/{account}.json');r.darena.enabled=True
            for source in ('account1','account2'):
                for shade in (None,(0,0,0),(120,80,30)):
                    im=self.image(source).resize((1000,562),Image.Resampling.LANCZOS)
                    if shade is not None:ImageDraw.Draw(im).rectangle((0,0,800,45),fill=shade)
                    for size in ((1000,562),(1280,720),(1920,1080)):
                        with self.subTest(account=account,source=source,shade=shade,size=size):
                            self.assertEqual(r.recognize(im.resize(size,Image.Resampling.LANCZOS)).state,'darena_prep')
    def test_each_fixed_control_required_and_normal_mode_never_claimed(self):
        for account in ('account1','account2','account3'):
            r=Recognizer(ROOT/f'profiles/{account}.json');r.darena.enabled=True
            for box in ((844,362,892,395),(817,398,925,429),(818,480,922,514)):
                im=self.image().resize((1000,562),Image.Resampling.LANCZOS)
                ImageDraw.Draw(im).rectangle((0,0,800,45),fill='black')
                ImageDraw.Draw(im).rectangle(box,fill='black')
                self.assertNotEqual(r.recognize(im).state,'darena_prep')
            r.darena.enabled=False
            self.assertNotEqual(r.recognize(self.image()).state,'darena_prep')
    def test_first_stable_preparation_starts_and_fresh_changed_screen_blocks(self):
        for account in ('account1','account2','account3'):
            for changed in (False,True):
                f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
                w=f.w;c=w.dimension_arena;c.request(account,lambda *a:None)
                o=Observation('darena_prep',{},{});f.rec.observation=Observation('unknown',{}, {}) if changed else o
                w.streak=2;c.tick(o,1)
                self.assertEqual(len(f.adb.taps),0 if changed else 1)
                if not changed:self.assertEqual(w.last_action,'darena_start')
