"""2026-12-08 17:49/23:06 옥절 (user 12-09 "옥절은 왜저렇게 자꾸 멈춰요 ? 조치좀해요 제대로"): a sale screen opened
without our input -> exploration_sale_unverified; the pause lasted until a manual resume although the village
was back. Design 06, 2026-12-09 section."""
import unittest
from swmanager.vision import Observation
from tests import test_safety


class ForeignSaleHomeRecovery(unittest.TestCase):
    def setUp(self):
        self.f = test_safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.w.exploration_cycle.begin()

    def obs(self, state='dungeon_home'):
        o = Observation(state, {'menu': 'basic', 'energy': 78}, {})
        self.f.rec.observation = o
        return o

    def test_two_village_checks_resume_without_input(self):
        w = self.w; w.pause('exploration_sale_unverified')
        o = self.obs()
        self.assertFalse(w.exploration_cycle.recover(o)); self.assertTrue(w.paused.is_set())
        self.assertTrue(w.exploration_cycle.recover(o)); self.assertFalse(w.paused.is_set())
        self.assertEqual(self.f.adb.taps, [])

    def test_sale_screen_between_checks_restarts_the_count(self):
        w = self.w; w.pause('exploration_sale_unverified')
        self.assertFalse(w.exploration_cycle.recover(self.obs()))
        self.assertFalse(w.exploration_cycle.recover(self.obs('exploration_sale_confirm')))
        self.assertFalse(w.exploration_cycle.recover(self.obs())); self.assertTrue(w.paused.is_set())
        self.assertTrue(w.exploration_cycle.recover(self.obs()))
        self.assertEqual(self.f.adb.taps, [])

    def test_our_sale_or_purchase_never_resumes_this_way(self):
        for key in ('operation', 'operation_kind', 'purchase_sent', 'product_verified'):
            w = self.w; w.pause('exploration_sale_unverified')
            w.exploration_cycle.task[key] = 'x'
            for _ in range(3):self.assertFalse(w.exploration_cycle.recover(self.obs()), key)
            self.assertTrue(w.paused.is_set(), key)
            w.exploration_cycle.task.pop(key)

    def test_manual_pause_is_kept(self):
        w = self.w; w.pause('exploration_sale_unverified'); w.store.flag(w.id, 'manual_pause', True)
        for _ in range(3):self.assertFalse(w.exploration_cycle.recover(self.obs()))
        self.assertTrue(w.paused.is_set())

    def test_screen_and_transition_pauses_also_recover(self):
        for reason in ('exploration_screen_unverified', 'exploration_transition_unverified'):
            w = self.w; w.pause(reason)
            self.assertFalse(w.exploration_cycle.recover(self.obs()), reason)
            self.assertTrue(w.exploration_cycle.recover(self.obs()), reason)
            self.assertFalse(w.paused.is_set(), reason)

    def test_other_reasons_untouched(self):
        w = self.w; w.pause('exploration_purchase_unverified')
        for _ in range(3):self.assertFalse(w.exploration_cycle.recover(self.obs()))
        self.assertTrue(w.paused.is_set())


if __name__ == '__main__':
    unittest.main()
