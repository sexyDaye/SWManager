"""2026-12-13 18:19 희옥 (user "희옥이 조치하고 쟤 언제부터 저랬던거야"): the game-start order's death30 step opened the
repeat window while the automatic Inferas (red energy) batch was running -> 'No recovery rule for dimension_running'.
Mailbox / death30 / World Boss wait for the batch; exploration still runs. Design 19."""
import time
import unittest
from types import SimpleNamespace

from swmanager import morning_routine as morning
import test_morning_order_20261117 as order_fixture


class MorningWaitsForDimension(unittest.TestCase):
    def setUp(self):
        self.f = order_fixture.MorningOrder()

    def phase(self, w, name, at=None):
        t = morning.task(w); t.update({'phase': name, 'phase_at': time.time() if at is None else at}); morning.save(w, t)

    def test_running_inferas_batch_holds_dungeon_mailbox_and_boss_all_accounts(self):
        for n in (1, 2, 3):
            for name in ('mailbox', 'dungeon', 'world_boss'):
                w, order = self.f.worker(n)
                w.mailbox_cycle = SimpleNamespace(options={'enabled': True}, task={'last_slot': '2000-01-01T00'})
                w.dimension_cycle = SimpleNamespace(active=True, task={'enabled': True, 'phase': 'running'})
                self.phase(w, name)
                self.assertFalse(morning.tick(w, self.f.home(), 1), (n, name))
                self.assertEqual(morning.task(w)['phase'], name)
                self.assertTrue(morning.task(w)['dimension_wait'])
                self.assertEqual(order, [])
                w.start_remote.assert_not_called()

    def test_mailbox_timer_restarts_after_the_batch(self):
        w, _ = self.f.worker(3)
        w.mailbox_cycle = SimpleNamespace(options={'enabled': True}, task={'last_slot': '2000-01-01T00'})
        w.dimension_cycle = SimpleNamespace(active=True, task={'enabled': True})
        self.phase(w, 'mailbox', at=time.time() - 3600)
        morning.tick(w, self.f.home(), 1)
        w.dimension_cycle.active = False
        self.assertTrue(morning.tick(w, self.f.home(), 2))   # holds the village for the mailbox, no 6-min timeout
        t = morning.task(w)
        self.assertEqual(t['phase'], 'mailbox')
        self.assertNotIn('dimension_wait', t)

    def test_dungeon_starts_after_the_batch_ends(self):
        w, order = self.f.worker(2)
        w.dimension_cycle = SimpleNamespace(active=True, task={'enabled': True})
        self.phase(w, 'dungeon')
        morning.tick(w, self.f.home(), 1)
        w.start_remote.assert_not_called()
        w.dimension_cycle.active = False
        morning.tick(w, self.f.home(), 2)
        self.assertEqual(w.start_remote.call_count, 1)

    def test_exploration_is_not_held(self):
        w, _ = self.f.worker(1)
        w.dimension_cycle = SimpleNamespace(active=True, task={'enabled': True})
        self.phase(w, 'exploration')
        morning.tick(w, self.f.home(), 1)
        self.assertNotIn('dimension_wait', morning.task(w))


if __name__ == '__main__':
    unittest.main()
