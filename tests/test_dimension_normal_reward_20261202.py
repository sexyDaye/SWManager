"""2026-12-02 23:05 다에 (설계 07 12-02 23:15 절, 세 계정 공통):
1. The Inferas batch had ended long ago (red 5 = one run at 22:21) but the task stayed 'running'. After a manager
   restart the ordinary dragon reward (sell_select, opened by an Arena drain the restart dropped) had no owner.
2. The unknown-screen timer started before a pause and paused the account 1 s after the resume.
"""
import time
import unittest

from swmanager.vision import Observation
import test_safety as fixture

ACCOUNTS = ('account1', 'account2', 'account3')


class NormalRewardAfterBatch(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def cycle(self, account, red=5, age=3600, phase='running'):
        w = self.f.worker(account)[0]
        c = w.dimension_cycle; c.task = {}; c.start('inferath')       # same account again: fresh task
        c.task.update(automatic=True, phase=phase, inflight=True, count=1, red_energy=red,
                      energy_updated=time.time() - age)
        c.save()
        return w, c

    def sale(self):
        return Observation('sell_select', {'targets': '1'}, {})

    def test_finished_batch_reward_goes_to_the_shared_sale_engine(self):
        for account in ACCOUNTS:
            w, c = self.cycle(account)
            self.assertTrue(c.batch_over())
            self.assertFalse(c.tick(self.sale(), 0), account)            # not consumed: engine sells it
            self.assertEqual(c.task['phase'], 'exit_sale')
            self.assertEqual(c.task['exit_reason'], 'normal_reward_after_batch')
            self.assertFalse(c.task['inflight'])
            self.assertFalse(w.paused.is_set())
            self.assertFalse(c.tick(self.sale(), 1))                      # exiting: shared audited sale engine
            self.assertEqual(self.f.adb.taps, [])

    def test_batch_that_may_still_run_or_unknown_reading_keeps_waiting(self):
        for account in ACCOUNTS:
            for red, age, phase in ((150, 600, 'running'), (None, 3600, 'running'), (5, 3600, 'navigate'),
                                    (5, 200, 'running')):
                w, c = self.cycle(account, red, age, phase)
                self.assertFalse(c.batch_over(), (account, red, age, phase))
                self.assertTrue(c.tick(self.sale(), 0))
                self.assertEqual(c.task['phase'], phase)
                self.assertFalse(w.paused.is_set())

    def test_trade_in_flight_keeps_priority(self):
        for account in ACCOUNTS:
            w, c = self.cycle(account)
            w.operation = 'pending-sale'
            self.assertTrue(c.tick(self.sale(), 0))
            self.assertEqual(c.task['phase'], 'running')
            w.operation = None

    def test_unknown_timer_does_not_count_time_away(self):
        for account in ACCOUNTS:
            w, c = self.cycle(account, red=150, age=60)
            unknown = Observation('unknown', {}, {})
            c.task.update(unknown_since=time.time() - 1000, unknown_seen=time.time() - 900)   # paused 15 min
            self.assertTrue(c.tick(unknown, 0))
            self.assertFalse(w.paused.is_set(), account)
            self.assertLess(time.time() - c.task['unknown_since'], 5)
            c.task.update(unknown_since=time.time() - 200, unknown_seen=time.time() - 2)       # watched 3+ min
            c.tick(unknown, 1)
            self.assertTrue(w.paused.is_set())
            self.assertEqual(w.reason, 'dimension_screen_unverified')

    def test_paused_account_recovers_only_for_a_finished_batch(self):
        for account, red, age, recovers in (('account1', 5, 3600, True), ('account2', 5, 3600, True),
                                            ('account3', 5, 3600, True), ('account1', 150, 600, False)):
            w, c = self.cycle(account, red, age)
            w.pause('dimension_screen_unverified'); w.next_recovery_check = 0
            w.rec.observation = self.sale()
            w.check_recovery(20); w.check_recovery(21)
            self.assertEqual(not w.paused.is_set(), recovers, (account, red, age))


if __name__ == '__main__':
    unittest.main()
