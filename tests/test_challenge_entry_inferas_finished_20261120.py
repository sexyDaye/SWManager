"""2026-11-20 14:36 account3 (all accounts): a challenge request found the
finished Inferas window (energy shortage, 26/30) on the arena lobby. The
challenge-entry return home had no route for it and paused after 180 s
(activity_unknown_screen). It now settles it through the audited dimension
exit, exactly like World Boss, then enters the challenge from home.
"""
import time, unittest
from types import SimpleNamespace
from unittest.mock import Mock

import test_safety as safety
from swmanager.vision import Observation
from _crystal_legacy import setUpModule, tearDownModule


class ChallengeEntryOverFinishedInferas(unittest.TestCase):
    def setUp(self):
        self.f = safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups); self.clock = 100

    def account(self, n):
        w, _, _ = self.f.worker('account' + str(n))
        w.rec.profile['size'] = [32, 32]; w.rec.world_boss = SimpleNamespace(enabled=False)
        w.arena_cycle.tap = Mock(return_value=True); w.streak = 2
        w.challenge.activate = Mock()
        return w

    def step(self, w, state, facts=None):
        o = Observation(state, facts or {}, {}); w.rec.observation = o; w.streak = 2; self.clock += 6
        return w.activity.tick(o, self.clock)

    def test_finished_inferas_is_settled_then_challenge_starts_all_accounts(self):
        for n in (1, 2, 3):
            w = self.account(n); d = w.dimension_cycle
            d.task = {'enabled': False, 'regions': ['inferath'], 'index': 0, 'phase': 'background_for_world_arena'}
            cb = Mock(); w.activity.request('cid-%d' % n, 'challenge_entry', cb)
            self.assertTrue(self.step(w, 'dimension_finished', {'region': 'inferath', 'stage': 5,
                                                                'energy_shortage_verified': True}))
            self.assertTrue(d.exiting); self.assertFalse(d.task['sale_verified'])
            self.assertNotIn('unknown_since', w.activity.task)
            self.assertFalse(w.paused.is_set())
            d.task['sale_verified'] = True
            self.step(w, 'dungeon_home', {'menu': 'basic'})
            self.assertFalse(d.active)
            w.challenge.activate.assert_called_once_with('cid-%d' % n, cb)


if __name__ == '__main__':
    unittest.main()
