"""2026-12-09 08:31 옥절 (user "옥절은 왜저렇게 자꾸 멈춰요 ? 조치좀해요 제대로"): a World Boss run left active from 00:04
(night adb loss) and the game-start order (mailbox / exploration) waited on each other at the village. Design 19."""
import time
import unittest
from types import SimpleNamespace

from swmanager import morning_routine as morning
import test_morning_order_20261117 as order_fixture


class MorningYieldsToWorldBoss(unittest.TestCase):
    def setUp(self):
        self.f = order_fixture.MorningOrder()

    def phase(self, w, name):
        t = morning.task(w); t.update({'phase': name, 'phase_at': time.time()}); morning.save(w, t)

    def test_active_world_boss_runs_first_in_every_phase_all_accounts(self):
        for n in (1, 2, 3):
            for name in ('mailbox', 'exploration', 'dungeon'):
                w, order = self.f.worker(n)
                w.mailbox_cycle = SimpleNamespace(options={'enabled': True}, task={'last_slot': '2000-01-01T00'})
                w.world_boss = SimpleNamespace(active=True, task={'enabled': True, 'phase': 'entry'})
                self.phase(w, name)
                self.assertFalse(morning.tick(w, self.f.home(), 1), (n, name))
                self.assertEqual(morning.task(w)['phase'], name)
                self.assertEqual(order, [])

    def test_order_holds_village_again_after_world_boss_ends(self):
        w, _ = self.f.worker(2)
        w.mailbox_cycle = SimpleNamespace(options={'enabled': True}, task={'last_slot': '2000-01-01T00'})
        w.world_boss = SimpleNamespace(active=False, task={'enabled': False})
        self.phase(w, 'mailbox')
        self.assertTrue(morning.tick(w, self.f.home(), 1))


if __name__ == '__main__':
    unittest.main()
