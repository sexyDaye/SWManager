import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw
from swmanager.vision import Recognizer,Observation
from tests import test_safety

ROOT=Path(__file__).resolve().parents[1]

class ArenaServerEnding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=Recognizer(ROOT/'profiles/account2.json')
        cls.raw=Image.open(ROOT/'qa-native/arena-server-ending-20261019/notice.png').convert('RGB')

    def worker(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.cfg['arena_rivals_enabled']=True;w.streak=2;w.arena_cycle.set_phase('drain')
        o=Observation('arena_server_notice',{'arena_action':'arena_server_notice_close','arena_xy':[500,340]}, {})
        f.rec.observation=o
        return f,w,o

    def test_live_notice_and_old_notice_at_multiple_sizes(self):
        for raw in (self.raw,Image.open(ROOT/'profiles/templates/arena/server_notice_live_20261017.png').convert('RGB')):
            for width in (1000,1244,1280,1920):
                o=self.r.recognize(raw.resize((width,round(width*.562)),Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'arena_server_notice');self.assertEqual(o.facts['arena_xy'],[500,340])

    def test_each_text_line_and_button_are_required(self):
        for a in self.r.arena.rules['arena_server_notice_ending']['anchors']:
            im=self.raw.resize((1000,562),Image.Resampling.LANCZOS)
            ImageDraw.Draw(im).rectangle(a['roi'],fill=(50,30,20))
            self.assertNotEqual(self.r.recognize(im).state,'arena_server_notice',a['file'])

    def test_close_preserves_drain_and_never_spends_a_wing(self):
        f,w,o=self.worker();a=w.arena_cycle
        a.tick(o,20)
        self.assertEqual(w.last_action,'arena_server_notice_close');self.assertEqual(a.phase,'drain')
        self.assertFalse(a.pending_start);self.assertFalse(f.store.unresolved(w.id));self.assertEqual(len(f.adb.taps),1)
        for now in (24,28,32):w.streak=2;a.tick(o,now)
        self.assertEqual(len(f.adb.taps),3);self.assertEqual(w.reason,'arena_notice_close_unverified')

    def test_unresolved_emergency_and_changed_frame_block_close(self):
        for guard in ('operation','emergency','changed'):
            f,w,o=self.worker()
            if guard=='operation':w.operation=f.store.begin(w.id,'sale','test')
            elif guard=='emergency':w.emergency.set()
            else:f.rec.observation=Observation('unknown',{}, {})
            w.arena_cycle.tick(o,20);self.assertFalse(f.adb.taps,guard)

    def test_unknown_pause_recovers_on_verified_notice_but_manual_stop_stays(self):
        for manual in (False,True):
            f,w,o=self.worker();w.pause('arena_navigation_unverified');w.next_recovery_check=0
            if manual:f.store.flag(w.id,'manual_pause',True)
            w.check_recovery(20);w.check_recovery(21)
            self.assertEqual(w.paused.is_set(),manual);self.assertFalse(f.adb.taps)
