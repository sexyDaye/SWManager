"""2026-11-22 11:00 account3 (manual pause since 11-21 22:08): the running game sat on the
extra-data dialog; prepare marked it 'ready_paused' at once and nobody accepted it.
A running paused game on a login screen gets the bounded login-only route (all accounts)."""
import unittest
from unittest.mock import patch

import test_daily_startup_20261117 as fixture


class PausedRunningLoginScreen(unittest.TestCase):
    def setUp(self):
        self.base = fixture.DailyStartupTests(); self.base.setUp(); self.addCleanup(self.base.doCleanups)
        self.s = self.base.service; self.s.settings['prepare_while_paused'] = True
        self.base.launcher.last_open_launched = False
        for w in self.base.workers:
            w.store.flag(w.id, 'manual_pause', 'user_pause'); w.paused.set(); w.reason = 'user_pause'

    def test_login_screen_runs_the_login_route_and_keeps_the_pause(self):
        with patch('swmanager.startup_login.run') as login, patch.object(self.s, 'login_screen', return_value=True):
            for w in self.base.workers:
                if self.s.blocked(w, for_login=True):
                    self.skipTest('fixture blocks a user pause for login')
                self.s.prepare(w, '2026-11-22')
                self.assertEqual(w.daily_startup['phase'], 'ready_paused', w.id)
                self.assertTrue(w.paused.is_set())
        self.assertEqual(login.call_count, 3)

    def test_normal_game_screen_keeps_the_quick_ready(self):
        with patch('swmanager.startup_login.run') as login, patch.object(self.s, 'login_screen', return_value=False):
            for w in self.base.workers:
                if self.s.blocked(w, for_login=True):
                    self.skipTest('fixture blocks a user pause for login')
                self.s.prepare(w, '2026-11-22')
                self.assertEqual(w.daily_startup['phase'], 'ready_paused')
            login.assert_not_called()

    def test_challenge_owned_never_runs_it(self):
        with patch('swmanager.startup_login.run') as login, patch.object(self.s, 'login_screen', return_value=True) as check:
            for w in self.base.workers:
                w.store.flag(w.id, 'manual_pause', 'challenge_owned')
                self.s.prepare(w, '2026-11-22')
            login.assert_not_called(); check.assert_not_called()


if __name__ == '__main__':
    unittest.main()
