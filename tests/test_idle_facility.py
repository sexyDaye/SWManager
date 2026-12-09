import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw
from swmanager.vision import Recognizer
from tests import test_safety

ROOT=Path(__file__).resolve().parents[1]

class IdleFacility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=Recognizer(ROOT/'profiles/account1.json')
        cls.raw=Image.open(ROOT/'qa-native/arena-settlement-20261020/idle-home.png').convert('RGB')

    def test_idle_building_without_badge_scales_and_moves(self):
        for width in (800,1000,1140,1280,1920):
            n=self.raw.resize((width,round(width*.562))).resize((1000,562),Image.Resampling.LANCZOS)
            for dx,dy in ((0,0),(-100,-120),(80,-70)):
                im=n.copy();im.paste(n.crop((488,390,637,459)),(488+dx,390+dy))
                point=self.r.arena.locate_idle_facility(im,near=[582+dx,407+dy])
                self.assertIsNotNone(point,(width,dx,dy))
                self.assertLessEqual(max(abs(a-b) for a,b in zip(point,[582+dx,407+dy])),4)

    def test_both_independent_parts_are_required(self):
        for box in ((490,390,525,435),(546,390,690,460)):
            im=self.raw.resize((1000,562),Image.Resampling.LANCZOS)
            ImageDraw.Draw(im).rectangle(box,fill='black')
            self.assertIsNone(self.r.arena.locate_idle_facility(im,near=[582,407]))

    def test_current_account1_timer_facility_uses_two_stone_posts(self):
        raw=Image.open(ROOT/'qa-native/facility-20261023/home.png').convert('RGB')
        for width in (1000,1250,1920):
            im=raw.resize((width,round(width*.562)),Image.Resampling.LANCZOS).resize((1000,562),Image.Resampling.LANCZOS)
            point=self.r.arena.locate_idle_facility(im,near=[590,448])
            self.assertIsNotNone(point)
            self.assertLessEqual(max(abs(a-b) for a,b in zip(point,[590,448])),4)
        for box in ((496,423,522,462),(649,423,675,462)):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS);ImageDraw.Draw(im).rectangle(box,fill='black')
            self.assertIsNone(self.r.arena.locate_idle_facility(im,near=[590,448]))

    def worker(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.rec=self.r;f.adb.capture=lambda:self.raw
        w.remote_ticket={'action':'dungeon:dragon','phase':'requested','expires':999999999,'callback':lambda *args:None}
        o=self.r.recognize(self.raw)
        self.assertTrue(o.facts.get('idle_facility_verified'))
        return f,w,o

    def test_fresh_idle_navigation_skips_expensive_ocr_before_mouse_down(self):
        f,w,o=self.worker()
        with patch.object(self.r,'recognize',side_effect=[o,o]) as full:
            w.tick(20);w.tick(20.1)
        self.assertEqual(full.call_count,2);self.assertEqual(w.last_action,'select_battle_facility')
        self.assertEqual(len(f.adb.taps),1)

    def test_changed_fresh_popup_or_missing_post_never_clicks(self):
        for kind in ('popup','post'):
            f,w,o=self.worker();calls=[0]
            changed=self.raw.resize((1000,562),Image.Resampling.LANCZOS)
            if kind=='popup':changed=Image.open(ROOT/'qa-native/siege-result-20261019/result.png').convert('RGB')
            else:ImageDraw.Draw(changed).rectangle((495,400,520,431),fill='black')
            def capture():
                calls[0]+=1
                return self.raw if calls[0]<=2 else changed
            f.adb.capture=capture
            with patch.object(self.r,'recognize',side_effect=[o,o]):w.tick(20);w.tick(20.1)
            self.assertFalse(f.adb.taps,kind)

    def test_independent_live_frames_with_different_rotor_glow(self):
        raw=Image.open(ROOT/'qa-native/arena-settlement-20261020/idle-second-frame.png').convert('RGB')
        for width in (800,1000,1140,1280,1920):
            im=raw.resize((width,round(width*.562))).resize((1000,562),Image.Resampling.LANCZOS)
            point=self.r.arena.locate_idle_facility(im)
            self.assertIsNotNone(point,width)
            self.assertLessEqual(max(abs(a-b) for a,b in zip(point,[582,407])),4)

    def test_timer_facility_with_mana_icon_covering_front_base(self):
        raw=Image.open(ROOT/'qa-native/arena-settlement-20261020/timer-home-account2.png').convert('RGB')
        for width in (800,1000,1137,1280,1920):
            im=raw.resize((width,round(width*.562))).resize((1000,562),Image.Resampling.LANCZOS)
            # 2026-12-06: the full scan is time-boxed and resumes on the next frame; live it sees every frame.
            point=next((p for p in (self.r.arena.locate_idle_facility(im) for _ in range(8)) if p),None)
            self.assertIsNotNone(point,width)
            self.assertLessEqual(max(abs(a-b) for a,b in zip(point,[519,279])),4)
        for box in ((437,258,464,299),(573,258,600,299)):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS);ImageDraw.Draw(im).rectangle(box,fill='black')
            self.assertIsNone(self.r.arena.locate_idle_facility(im,near=[519,279]))
