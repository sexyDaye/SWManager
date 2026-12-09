import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw
from tests import test_safety
from swmanager.vision import Recognizer,Observation

ROOT=Path(__file__).resolve().parents[1]

class FastArenaHome(unittest.TestCase):
    def setUp(self):
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.w.rec=Recognizer(ROOT/'profiles/account1.json');self.w.streak=2
        self.raw=Image.open(ROOT/'qa-native/arena-latency-20261019/home.png').convert('RGB')
        self.o=Observation('dungeon_home',{'menu':'basic','arena_action':'arena_world','arena_xy':[563,508],'wings':5},{})
        self.f.adb.capture=lambda:self.raw

    def test_world_navigation_skips_expensive_recognition_but_still_rechecks_menu(self):
        with patch.object(self.w.rec,'recognize',side_effect=AssertionError('heavy recognition must not consume frame lifetime')):
            self.assertTrue(self.w.arena_cycle.tap(self.o,'arena_world',[563,508],20))
        self.assertEqual(len(self.f.adb.taps),1)

    def test_changed_menu_popup_and_wrong_target_never_click(self):
        for kind in ('menu','popup','target'):
            self.w.arena_cycle.last_input=-100;self.w.streak=2
            if kind=='menu':
                self.raw=Image.new('RGB',self.raw.size)
            elif kind=='popup':
                self.raw=Image.open(ROOT/'qa-native/yellow-return-20261019/rune-inspection.png').convert('RGB')
            else:self.raw=Image.open(ROOT/'qa-native/arena-latency-20261019/home.png').convert('RGB')
            self.assertFalse(self.w.arena_cycle.tap(self.o,'arena_world',[500,500] if kind=='target' else [563,508],30))
        self.assertFalse(self.f.adb.taps)

    def test_emergency_blocks_fast_navigation_and_battle_start_keeps_full_recognition(self):
        self.w.emergency.set()
        self.assertFalse(self.w.arena_cycle.tap(self.o,'arena_world',[563,508],20));self.w.emergency.clear()
        current=Observation('arena_preparation',{'arena_action':'arena_start','arena_xy':[867,394]}, {})
        with patch.object(self.w.rec,'recognize',return_value=Observation('unknown',{},{})) as full:
            self.assertFalse(self.w.arena_cycle.tap(current,'arena_start',[867,394],30));full.assert_called_once()
        self.assertFalse(self.f.adb.taps)
