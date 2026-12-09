from unittest.mock import patch
import unittest
from pathlib import Path
from types import SimpleNamespace
from PIL import Image
from swmanager.vision import Recognizer,Observation
from swmanager.reports import account_summary,format_report
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]
class BuildingProgressTests(unittest.TestCase):
    def test_all_counts_in_building_context(self):
        import numpy as np
        r=Recognizer(ROOT/'profiles/account1.json')
        base=Image.open(ROOT/'profiles/templates/arena/home_repeat_active.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        # Composed glyph fixtures exercise every count; real screenshots are
        # tested separately and are never claimed to cover 31 live captures.
        for count in range(31):
            im=base.copy();im.paste((35,15,20),(663,191,711,209))
            text=f'{count}/30';x=687-(len(text)*8)//2
            for char in text:
                glyph=Image.fromarray(np.asarray(r.energy_bank[char][0],dtype=np.uint8)*255).resize((6 if char=='/' else 7,13),Image.Resampling.NEAREST)
                im.paste(Image.new('RGB',glyph.size,'white'),(x,193),glyph);x+=7 if char=='/' else 8
            for size in ((1000,562),(1280,720),(1920,1080)):
                with self.subTest(count=count,size=size):
                    self.assertEqual(r.read_progress(im.resize(size,Image.Resampling.LANCZOS)),{'count':count,'total':30,'source':'building'})

    def test_real_badges_across_resolutions(self):
        r=Recognizer(ROOT/'profiles/account1.json')
        for name,count in [('home_repeat_active',15),('home_progress_user_20261016',7),('home_progress_28_20261016',28)]:
            raw=Image.open(ROOT/'profiles/templates/arena'/f'{name}.png').convert('RGB')
            for size in (raw.size,(1280,720),(1920,1080)):
                with self.subTest(name=name,size=size):
                    self.assertEqual(r.read_progress(raw.resize(size,Image.Resampling.LANCZOS)),{'count':count,'total':30,'source':'building'})
        im=raw.resize((1000,562),Image.Resampling.LANCZOS)
        im.paste((20,30,40),r.navigation.building_progress_roi(im))
        self.assertIsNone(r.read_progress(im))

    def test_badge_position_and_zoom_change_without_new_digit_samples(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        im=Image.open(ROOT/'profiles/templates/arena/home_progress_28_20261016.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        badge=im.crop((612,223,675,284))
        for scale,point in ((.95,(700,300)),(1.1,(400,320)),(1.25,(650,200))):
            t=im.copy();t.paste((60,90,45),(610,220,678,286))
            t.paste(badge.resize((round(badge.width*scale),round(badge.height*scale)),Image.Resampling.LANCZOS),point)
            self.assertEqual(r.read_progress(t),{'count':28,'total':30,'source':'building'})
        # At a heavily reduced glyph size an unreadable result must stay unknown.
        t=im.copy();t.paste((60,90,45),(610,220,678,286))
        t.paste(badge.resize((round(badge.width*.8),round(badge.height*.8)),Image.Resampling.LANCZOS),(300,200))
        self.assertIn(r.read_progress(t),(None,{'count':28,'total':30,'source':'building'}))

    def test_building_count_reaches_shared_mobile_status(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.record_progress({'count':8,'total':30,'source':'building'})
        self.assertEqual(w.status()['progress']['source'],'building')
        s=w.status();s.update(state='dungeon_home',paused=False,last_seen=w.progress['updated'],arena_phase='',arena_returning=False)
        c=account_summary(s,w.progress['updated']);self.assertIn('8 / 30',c['progress'])
        self.assertIn('8 / 30',format_report([s]))

    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_home_commands_open_verified_repeat_before_purchase_or_restart(self):
        for action in ('purchase','restart'):
            f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
            w=f.w;w.remote_ticket=None;w.rec.navigation=SimpleNamespace(specs={'registered':True})
            w.rec.profile['size']=[32,32];w.rec.profile['actions']['open_remote_charge']=[4,5]
            w.rec.observation=Observation('dungeon_home',{'menu':'repeat'}, {})
            w.start_remote('home-'+action,action,lambda *a:None)
            self.assertEqual(w.plan(w.rec.observation)[0],'open_repeat')
            self.assertEqual(f.adb.taps,[])

if __name__=='__main__':unittest.main()
