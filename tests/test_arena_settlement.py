import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw
from swmanager.vision import Recognizer,Observation
from tests import test_safety

ROOT=Path(__file__).resolve().parents[1]

class ArenaSettlement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=Recognizer(ROOT/'profiles/account2.json')
        cls.raw=Image.open(ROOT/'qa-native/arena-settlement-20261020/notice.png').convert('RGB')

    def worker(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.cfg['arena_rivals_enabled']=True;w.streak=2;a=w.arena_cycle;a.set_phase('drain')
        o=Observation('arena_server_notice',{'arena_action':'arena_server_notice_close','arena_xy':[500,340],'settlement_notice':True}, {})
        f.rec.observation=o
        return f,w,a,o

    def test_actual_settlement_notice_sizes_and_missing_anchors(self):
        for width in (800,1000,1137,1280,1920):
            o=self.r.recognize(self.raw.resize((width,round(width*.562)),Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'arena_server_notice');self.assertTrue(o.facts['settlement_notice'])
        for a in self.r.arena.rules['arena_server_notice_settlement']['anchors']:
            im=self.raw.resize((1000,562),Image.Resampling.LANCZOS);ImageDraw.Draw(im).rectangle(a['roi'],fill='black')
            self.assertFalse(self.r.recognize(im).facts.get('settlement_notice'))

    def test_first_closes_and_repeated_notice_returns_with_cooldown(self):
        f,w,a,o=self.worker()
        with patch('swmanager.arena.time.time',return_value=1000):a.tick(o,20)
        self.assertEqual(a.phase,'drain');self.assertEqual(len(f.adb.taps),1)
        w.streak=2
        with patch('swmanager.arena.time.time',return_value=1005):a.tick(o,25)
        self.assertEqual(a.phase,'return');self.assertEqual(a.rivals_retry_after,625)
        self.assertTrue(f.store.flag(w.id,'arena_return_dragon'));self.assertFalse(f.store.unresolved(w.id))
        f.rec.observation=Observation('arena_lobby',{'arena_action':'arena_rivals','arena_xy':[860,354],'wings':9},{})
        w.streak=2;a.tick(f.rec.observation,29)
        self.assertEqual(w.last_action,'arena_back')

    def test_notice_during_return_is_closed_and_cooldown_survives_restart(self):
        f,w,a,o=self.worker();a.set_phase('return')
        with patch('swmanager.arena.time.time',return_value=1000):a.tick(o,20)
        self.assertEqual(w.last_action,'arena_server_notice_close');self.assertEqual(a.phase,'return')
        f.store.flag(w.id,'arena_settlement_notice',{'closed_at':1000,'count':1})
        with patch('swmanager.arena.time.time',return_value=1005):
            w2,adb,rec=f.worker(w.id);w2.cfg['arena_rivals_enabled']=True;w2.streak=2;rec.observation=o
            w2.arena_cycle.tick(o,25)
            self.assertEqual(w2.arena_cycle.phase,'return')
            w3,_,_=f.worker(w.id)
            self.assertGreater(w3.arena_cycle.rivals_retry_after,0)

    def test_stop_uncertain_transaction_and_changed_frame_do_not_close_or_count(self):
        for guard in ('stop','operation','changed'):
            f,w,a,o=self.worker()
            if guard=='stop':w.emergency.set()
            elif guard=='operation':w.operation=f.store.begin(w.id,'sale','test')
            else:f.rec.observation=Observation('unknown',{}, {})
            a.tick(o,20)
            self.assertFalse(f.adb.taps);self.assertFalse(f.store.flag(w.id,'arena_settlement_notice'))
