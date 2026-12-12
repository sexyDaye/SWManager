"""2026-12-12 17:59 칸다소바 (user "칸다소바는 아까 멈추랄때 안멈추고 지금왜저래"): the dashboard pause during
Dimension Arena became a 'go home then pause' activity; the fights went on for 10 more minutes and the account then
stopped as activity_unknown_screen. Pause now ends the request and pauses at once. All accounts."""
import unittest

import test_safety as fixture
from swmanager.vision import Observation

ACCOUNTS = ('account1', 'account2', 'account3')


class PauseDuringDimensionArena(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def test_pause_stops_dimension_arena_at_once_all_accounts(self):
        for account in ACCOUNTS:
            w, adb, rec = self.f.worker(account)
            request, paused = [], []
            w.start_remote('c1', 'dimension_arena', lambda *a: request.append(a))
            self.assertTrue(w.dimension_arena.active)
            w.dimension_arena.task.update(phase='fight', in_battle=True, fought=3, wins=1)
            w.start_remote('p1', 'pause', lambda *a: paused.append(a))
            self.assertFalse(w.dimension_arena.active, account)
            self.assertTrue(w.paused.is_set(), account)
            self.assertEqual(w.reason, 'user_pause', account)
            self.assertEqual(self.f.store.flag(w.id, 'manual_pause'), 'user_pause', account)
            self.assertFalse(w.activity.active, account)              # no deferred 'pause' activity left behind
            self.assertEqual((paused[-1][0], paused[-1][1]), ('p1', 'succeeded'), account)
            self.assertEqual((request[-1][0], request[-1][1]), ('c1', 'cancelled'), account)
            # Paused: the next fight frame sends nothing.
            taps = len(adb.taps)
            rec.observation = Observation('darena_lobby', {'darena_wings': 7}, {'verified': True})
            w.tick(100); w.tick(100.1)
            self.assertEqual(len(adb.taps), taps, account)

    def test_pause_without_dimension_arena_keeps_the_old_route(self):
        w, adb, rec = self.f.worker('account2')
        w.start_remote('p1', 'pause', lambda *a: None)
        self.assertEqual(w.activity.task.get('goal'), 'pause')


if __name__ == '__main__':
    unittest.main()
