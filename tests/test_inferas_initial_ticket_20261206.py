"""2026-12-06 12:31 희옥 (also 12-02 22:02): the idle dungeon return ('initial' ticket) reopened a
RUNNING Inferas batch; the ticket expired 5 min later -> remote_command_timeout, 1h40m stop.
The batch owns the screen: the local idle ticket is cancelled, never timed out. All accounts."""
import unittest

import test_safety as fixture
from swmanager.vision import Observation

ACCOUNTS = ('account1', 'account2', 'account3')
RUNNING = Observation('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 10, 'red_energy': 60},
                      {'dimension': True})


class InitialTicketDuringInferas(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def worker(self, account, *, inflight=True, ticket_initial=True):
        w, adb, rec = self.f.worker(account)
        w.cfg['auto_initial_dragon'] = True; w.streak = 2
        c = w.dimension_cycle; c.start('inferath')
        c.task.update(automatic=True, inflight=inflight, phase='running', peek_at=10**12)
        done = []
        w.remote_ticket = {'id': 'initial-' + w.id, 'action': 'dungeon:death', 'initial': ticket_initial,
                           'callback': lambda *a: done.append(a), 'phase': 'requested', 'expires': 50}
        return w, rec, done

    def test_running_inferas_cancels_idle_ticket_instead_of_timeout_all_accounts(self):
        for account in ACCOUNTS:
            with self.subTest(account=account):
                w, rec, done = self.worker(account)
                rec.observation = RUNNING
                for n in range(4):
                    w.tick(100 + n)        # well past the ticket's 5-minute deadline
                self.assertFalse(w.paused.is_set(), w.reason)
                self.assertIsNone(w.remote_ticket)
                self.assertEqual(done[0][1], 'cancelled')
                self.assertTrue(w.dimension_cycle.active)   # the batch keeps running

    def test_user_dungeon_command_still_times_out(self):
        # A real (non-initial) dungeon command keeps its deadline and pause.
        w, rec, done = self.worker('account3', ticket_initial=False)
        rec.observation = RUNNING
        for n in range(4):
            w.tick(100 + n)
        self.assertTrue(w.paused.is_set())
        self.assertEqual(w.reason, 'remote_command_timeout')

    def test_no_active_batch_keeps_old_behaviour(self):
        w, rec, done = self.worker('account3')
        w.dimension_cycle.task['enabled'] = False
        rec.observation = RUNNING
        for n in range(4):
            w.tick(100 + n)
        self.assertNotEqual(done[:1] and done[0][1], 'cancelled')


if __name__ == '__main__':
    unittest.main()
