"""2026-11-19 19:10: Arena > dimension also during an Inferas batch (all accounts)."""
import unittest
from unittest.mock import patch

import test_safety as fixture
from swmanager.vision import Observation

ACCOUNTS = ('account1', 'account2', 'account3')


class ArenaFirstDuringInferas(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def start(self, w):
        w.cfg['arena_rivals_enabled'] = True; w.streak = 2
        c = w.dimension_cycle; c.start('inferath'); c.task.update(automatic=True, inflight=True, phase='running')
        return c

    def test_village_check_with_five_or_more_wings_hands_home_to_arena(self):
        for account in ACCOUNTS:
            w = self.f.worker(account)[0]; c = self.start(w); a = w.arena_cycle
            home = Observation('dungeon_home', {'menu': 'repeat', 'wings': 7, 'red_energy': 95}, {})
            def accept(cid, cb):
                a.request = {'id': cid, 'returning': False}
            with patch.object(a, 'start_request', side_effect=accept) as start:
                self.assertFalse(c.tick(home, 100))      # the village belongs to Arena now
            start.assert_called_once()
            self.assertTrue(c.active)                     # the batch keeps running in the game

    def test_below_five_wings_reopens_inferas(self):
        for account in ACCOUNTS:
            w = self.f.worker(account)[0]; c = self.start(w); a = w.arena_cycle
            home = Observation('dungeon_home', {'menu': 'repeat', 'wings': 4, 'red_energy': 95}, {})
            with patch.object(a, 'start_request') as start, patch.object(c, 'decide', return_value=None) as decide:
                c.tick(home, 100)
            start.assert_not_called(); decide.assert_called_once()

    def test_arena_disabled_or_exiting_never_starts_arena(self):
        w = self.f.worker('account1')[0]; c = self.start(w); a = w.arena_cycle
        w.cfg['arena_rivals_enabled'] = False
        home = Observation('dungeon_home', {'menu': 'repeat', 'wings': 9}, {})
        with patch.object(a, 'start_request') as start, patch.object(c, 'decide', return_value=None):
            c.tick(home, 100)
        start.assert_not_called()


class DimensionArenaOverNotStartedInferas(unittest.TestCase):
    """2026-11-19 19:38 account1: Dimension Arena request on the Inferas preparation screen."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def worker(self, account, inflight=False):
        w = self.f.worker(account)[0]; w.streak = 2
        c = w.dimension_cycle; c.start('inferath'); c.task.update(automatic=True)
        if inflight: c.task.update(inflight=True, phase='running')
        w.dimension_arena.task = {'enabled': True, 'phase': 'enter'}
        return w, c

    def test_preparation_is_closed_then_handed_over_all_accounts(self):
        for account in ACCOUNTS:
            w, c = self.worker(account)
            prep = Observation('dimension_preparation', {'region': 'inferath', 'stage': 5, 'repeat': 30, 'start_xy': [869, 424],
                                                         'cancel_xy': [870, 515]}, {})
            with patch.object(w.arena_cycle, 'tap', return_value=True) as tap:
                self.assertTrue(c.tick(prep, 100))
            self.assertEqual(tap.call_args.args[1], 'dimension_cancel_preparation')
            lst = Observation('dimension_list', {'region': 'inferath', 'close_xy': [899, 51]}, {})
            with patch.object(w.arena_cycle, 'tap', return_value=True) as tap:
                c.tick(lst, 110)
            self.assertEqual(tap.call_args.args[1], 'dimension_close_list')
            home = Observation('dungeon_home', {'menu': 'basic', 'red_energy': 67}, {})
            self.assertFalse(c.tick(home, 120))
            self.assertFalse(c.active); self.assertTrue(c.task['resume_after_arena'])
            self.assertEqual(c.task['exit_reason'], 'dimension_arena_request')

    def test_dimension_arena_lets_the_not_started_batch_close_its_window(self):
        for account in ACCOUNTS:
            w, c = self.worker(account)
            w.dimension_arena.task['background_dimension'] = {'started': c.task['started'], 'region': c.current()}
            prep = Observation('dimension_preparation', {'region': 'inferath', 'stage': 5, 'repeat': 30, 'cancel_xy': [870, 515]}, {})
            self.assertFalse(w.dimension_arena.tick(prep, 100))      # does not hold the screen
            with patch.object(w.arena_cycle, 'tap', return_value=True) as tap:
                self.assertTrue(c.tick(prep, 100))
            self.assertEqual(tap.call_args.args[1], 'dimension_cancel_preparation')

    def test_restart_restarts_the_dimension_arena_stall_clock(self):
        import time
        from swmanager.dimension_arena import DimensionArenaCycle
        for account in ACCOUNTS:
            w = self.f.worker(account)[0]
            w.store.flag(w.id, DimensionArenaCycle.FLAG, {'enabled': True, 'phase': 'enter', 'progress_at': time.time() - 3600})
            cycle = DimensionArenaCycle(w)
            self.assertGreater(cycle.task['progress_at'], time.time() - 5)

    def test_running_batch_still_stays_in_the_background(self):
        for account in ACCOUNTS:
            w, c = self.worker(account, inflight=True)
            running = Observation('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 4}, {})
            with patch.object(w.arena_cycle, 'tap', return_value=True) as tap:
                self.assertFalse(c.tick(running, 100))
            tap.assert_not_called(); self.assertTrue(c.active)


if __name__ == '__main__':
    unittest.main()
