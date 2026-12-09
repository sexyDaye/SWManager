"""User 2026-11-11: a 30-run repeat that ends by defeat is retried in the same
dungeon unless a dungeon change was requested (all three accounts)."""
import unittest
from swmanager.vision import Observation
import test_safety as fixture


class DefeatRetryTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        self.w.cfg['arena_rivals_enabled'] = False
        self.w.crystal_blocked = True; self.w.balance_probe_due = False; self.w.next_balance_probe = 1e20

    def finish(self, **facts):
        w = self.w
        w.expected = {'finished_no_sale'}; w.deadline = 100
        w.rec.observation = Observation('finished', {'energy': '400', 'dungeon': 'death',
                                                     'repeat_defeated': 'true', **facts}, {})
        w.tick(0); w.tick(.1)

    def test_defeat_restarts_the_same_dungeon(self):
        self.finish()
        self.assertEqual(self.w.last_action, 'restart')
        self.assertFalse(self.w.paused.is_set())

    def test_defeat_with_a_dungeon_change_request_does_not_restart(self):
        self.w.remote_ticket = {'id': 'x', 'action': 'dungeon:dragon', 'callback': lambda *a: None,
                                'phase': 'requested', 'expires': 1e12}
        # It heads for the requested dungeon (dungeon selection), never 'restart'.
        with self.assertRaisesRegex(ValueError, 'select_dungeon'):
            self.finish()
        self.assertNotEqual(self.w.last_action, 'restart')


if __name__ == '__main__':
    unittest.main()
