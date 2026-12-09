import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from swmanager.vision import Recognizer,Observation
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]

class HomeRecoveryTests(unittest.TestCase):
    def test_hovered_repeat_menu_keeps_home_and_arena_identity(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        for name in ('account2-hover','account2-before'):
            raw=Image.open(ROOT/'qa-native/home-recovery'/f'{name}.png').convert('RGB')
            for size in (raw.size,(1280,720),(1920,1080)):
                o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'dungeon_home',(name,size))
                self.assertEqual(o.facts['arena_layout'],'arena_home_repeat')
                self.assertEqual(o.facts['menu'],'repeat')
                self.assertEqual(o.facts['arena_action'],'arena_deselect')
                self.assertFalse(o.facts.get('dungeon_complete'))
        im=raw.resize((1000,562),Image.Resampling.LANCZOS)
        for name in ('village_repeat','village_explore','village_info'):
            altered=im.copy();altered.paste((0,0,0),r.navigation.specs[name]['roi'])
            self.assertNotEqual(r.navigation.facts(altered).get('state'),'dungeon_home')

    def test_event_overlay_complete_needs_word_rim_and_facility(self):
        r=Recognizer(ROOT/'profiles/account1.json')
        raw=Image.open(ROOT/'qa-native/home-recovery/account1-before.png').convert('RGB')
        for size in (raw.size,(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertTrue(o.facts.get('dungeon_complete'),size)
            self.assertLessEqual(max(abs(a-b) for a,b in zip(o.facts['facility_button'],[691,372])),3)
        base=raw.resize((1000,562),Image.Resampling.LANCZOS)
        # Multiplier digits are excluded from recognition; no fixed X3 value.
        digits=base.copy();digits.paste((10,10,10),(682,338,701,355))
        self.assertIsNotNone(r.arena.locate_complete(digits))
        for box in ((650,361,735,385),(672,329,712,362),(645,386,737,458)):
            altered=base.copy();altered.paste((25,55,20),box)
            self.assertIsNone(r.arena.locate_complete(altered),box)

    def test_home_early_return_resets_continuous_unknown_timer(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.cfg['unknown_grace']=10
        with patch.object(w.arena_cycle,'tick',side_effect=lambda o,now:o.state=='dungeon_home'):
            w.rec.observation=Observation('unknown',{},{});w.tick(0)
            self.assertEqual(w.unrecognized_since,0)
            w.rec.observation=Observation('dungeon_home',{'menu':'repeat'},{});w.tick(9)
            self.assertIsNone(w.unrecognized_since)
            w.rec.observation=Observation('unknown',{},{});w.tick(11)
            self.assertFalse(w.paused.is_set())
            w.tick(22);self.assertEqual(w.reason,'unknown_screen_persisted')

    def test_unknown_recovery_reveals_only_without_manual_or_financial_guard(self):
        for guard in ('none','manual','purchase','emergency'):
            f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
            w=f.w;seen=[]
            f.adb.observe=lambda:(seen.append('active') or f.adb.capture())
            f.adb.observe_passive=lambda:(seen.append('passive') or f.adb.capture())
            w.pause('unknown_screen_persisted');w.next_recovery_check=0
            if guard=='manual':w.store.flag(w.id,'manual_pause','user_pause')
            if guard=='purchase':w.store.begin(w.id,'purchase',w.period(),90,2,180)
            if guard=='emergency':w.emergency.set()
            w.rec.observation=Observation('running',{},{});w.tick(0)
            self.assertEqual(seen,['active' if guard=='none' else 'passive'])
            self.assertEqual(f.adb.taps,[])

