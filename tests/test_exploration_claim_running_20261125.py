"""2026-11-25 account1 (다에): a claim begun from a completion marker opened an exploration
that was still running; the window stayed open every frame until the account paused
(exploration_transition_unverified). The running window must be read and folded."""
import unittest
from unittest.mock import patch

from swmanager.vision import Observation
import test_safety as fixture

HOUR = 3600


class ClaimFindsRunning(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        self.w.account['exploration'] = {'target': 'chaos5', 'recharge_enabled': True}
        self.c = self.w.exploration_cycle

    def frame(self, state, facts=None, now=0):
        self.f.rec.observation = Observation(state, facts or {}, {})
        self.w.tick(now); self.w.tick(now + .1)

    def test_running_window_opened_for_claim_is_read_and_folded(self):
        self.c.begin()                       # claim phase, not a start, settle or probe
        self.assertFalse(self.c.task.get('probe') or self.c.task.get('start_sent'))
        with patch.object(type(self.c), 'read_remaining', return_value={'remaining_seconds': 5 * HOUR + 3400}):
            self.frame('exploration_running', {'xy': [934, 80]}, 10)
        self.assertEqual(self.w.last_action, 'fold_exploration_running')
        timer = self.c.timer()
        self.assertTrue(timer['running'])
        self.assertAlmostEqual(timer['remaining'], 5 * HOUR + 3400, delta=5)


if __name__ == '__main__':
    unittest.main()
