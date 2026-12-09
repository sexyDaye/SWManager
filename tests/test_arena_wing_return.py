import unittest
from unittest.mock import patch
from swmanager.vision import Observation
from tests import test_safety

class ArenaWingReturn(unittest.TestCase):
    def worker(self,after=6,collected=True):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.cfg['arena_rivals_enabled']=True;w.streak=2;a=w.arena_cycle
        a.set_phase('drain');a.pending_start=True;a.prebattle_wings=6;a.reward_clicked=collected
        o=Observation('arena_rivals',{'wings':after,'arena_action':'arena_challenge','arena_xy':[800,148]}, {})
        f.rec.observation=o
        return f,w,a,o

    def test_collected_result_uses_fresh_balance_for_decrease_equal_and_increase(self):
        for after in (5,6,7,10):
            f,w,a,o=self.worker(after);a.tick(o,20)
            self.assertFalse(w.paused.is_set(),after);self.assertFalse(a.pending_start,after)
            self.assertEqual(w.last_action,'arena_challenge');self.assertEqual(a.prebattle_wings,after)
            self.assertEqual(len(f.adb.taps),1);self.assertFalse(f.store.unresolved(w.id))

    def test_adopted_battle_without_our_start_is_closed_on_a_settled_rivals_list(self):
        # 2026-11-27 account1: pending_start from an adopted (guild war) battle, no pre-battle wings, no reward.
        for account in ('account1','account2','account3'):
            f,w,a,o=self.worker(5,False);w.id=account;a.prebattle_wings=None
            a.tick(o,20)
            self.assertFalse(a.pending_start,account);self.assertFalse(w.paused.is_set(),account)
            self.assertEqual(w.last_action,'arena_challenge');self.assertEqual(a.prebattle_wings,5)
            self.assertFalse(f.store.unresolved(w.id))

    def test_adopted_battle_waits_for_a_settled_frame(self):
        f,w,a,o=self.worker(5,False);a.prebattle_wings=None;w.streak=1
        a.tick(o,20)
        self.assertTrue(a.pending_start);self.assertFalse(f.adb.taps)

    def test_zero_returns_without_starting_and_unreadable_never_guesses(self):
        for after in (0,None):
            f,w,a,o=self.worker(after);a.tick(o,20)
            self.assertFalse(f.adb.taps)
            if after==0:self.assertEqual(a.phase,'return');self.assertFalse(a.pending_start)
            else:self.assertTrue(a.pending_start)

    def test_reward_reconciliation_reuses_one_fresh_capture_for_next_rival(self):
        f,w,a,o=self.worker(5)
        with patch.object(f.adb, 'capture', wraps=f.adb.capture) as capture:
            with patch.object(f.rec, 'recognize', wraps=f.rec.recognize) as recognize:
                a.tick(o,20)
                capture.assert_called_once()
                recognize.assert_called_once()
        self.assertEqual(w.last_action, 'arena_challenge')
        self.assertEqual(len(f.adb.taps), 1)

    def test_missing_collected_result_does_not_authorize_equal_or_increased_balance(self):
        for after in (6,7):
            f,w,a,o=self.worker(after,False);a.tick(o,20)
            self.assertTrue(a.pending_start);self.assertFalse(f.adb.taps)

    def test_changed_fresh_frame_and_stop_preserve_pending_intent(self):
        for guard in ('changed','emergency','pause','manual','operation','unstable'):
            f,w,a,o=self.worker()
            if guard=='changed':f.rec.observation=Observation('arena_victory',{}, {})
            elif guard=='emergency':w.emergency.set()
            elif guard=='pause':w.paused.set()
            elif guard=='manual':f.store.flag(w.id,'manual_pause',True)
            elif guard=='operation':w.operation=f.store.begin(w.id,'sale','test')
            else:w.streak=1
            a.tick(o,20);self.assertTrue(a.pending_start,guard);self.assertFalse(f.adb.taps,guard)

    def test_persisted_collected_result_after_restart_does_not_replay_start(self):
        f,w,a,o=self.worker();a.save_context()
        w2,adb,rec=f.worker(w.id);w2.cfg['arena_rivals_enabled']=True;w2.streak=2;rec.observation=o
        w2.arena_cycle.tick(o,20)
        self.assertFalse(w2.arena_cycle.pending_start);self.assertEqual(w2.last_action,'arena_challenge')
        self.assertEqual(len(adb.taps),1);self.assertNotEqual(w2.last_action,'arena_start')
