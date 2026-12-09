"""2026-12-04 20:0x: a replay study run gives the account back for exploration and World Boss (user "탐색은 무조건",
"월보는 2시간에한번 … 다른건 해야지"). Read-only decisions over a temporary ledger; no device input here."""
import json
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools/claude'))
import replay_chores as rc  # noqa: E402

ACCOUNTS = ('account1', 'account2', 'account3')
HOUR = 3600


class Chores(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(); self.addCleanup(self.d.cleanup)
        self.db = Path(self.d.name) / 'ledger.sqlite3'
        con = sqlite3.connect(self.db)
        con.execute('create table account_flags(account text, name text, value text, primary key(account,name))')
        con.commit(); con.close()
        self.cfg = Path(self.d.name) / 'manager-config.json'
        self.cfg.write_text(json.dumps({'mode': 'live', 'accounts': [
            {'id': a, 'exploration': {'target': 'chaos5'}, 'activity_mode': 'normal'} for a in ACCOUNTS]}), encoding='utf8')
        self.now = time.time()

    def flag(self, account, name, value):
        con = sqlite3.connect(self.db)
        con.execute('insert or replace into account_flags values(?,?,?)', (account, name, json.dumps(value)))
        con.commit(); con.close()

    def due(self, account, last=None, now=None):
        return dict(rc.due(account, last, self.now if now is None else now, db_path=self.db, cfg_path=self.cfg))

    def done(self, account, keys, since, now):
        return rc.done(account, keys, since, now, db_path=self.db, cfg_path=self.cfg)

    def quiet(self, account):
        """Exploration running with 5 h left, World Boss 3/3 today."""
        self.flag(account, 'exploration_timer', {'running': True, 'remaining': 5 * HOUR, 'flow_at': self.now,
                                                 'read_at': self.now, 'repeat': False})
        self.flag(account, 'world_boss_auto', True)
        self.flag(account, 'world_boss_daily', {'day': rc.kst_day(self.now), 'played': 3})

    def test_okjeol_case_finished_exploration_and_boss_0_of_3_all_accounts(self):
        for a in ACCOUNTS:
            # 옥절 20:02: 5.74 h read at 13:33, counted down to 0 while paused; World Boss daily still yesterday's.
            self.flag(a, 'exploration_timer', {'running': True, 'remaining': 0.0, 'flow_at': self.now, 'read_at': self.now - 6.5 * HOUR})
            self.flag(a, 'world_boss_auto', True)
            self.flag(a, 'world_boss_daily', {'day': '2000-01-01', 'played': 3})
            self.flag(a, 'world_boss_check_at', self.now - 4 * HOUR)
            self.assertEqual(set(self.due(a)), {'exploration', 'world_boss'}, a)

    def test_nothing_due_while_exploration_runs_and_boss_is_done(self):
        for a in ACCOUNTS:
            self.quiet(a)
            self.assertEqual(self.due(a), {}, a)

    def test_countdown_since_last_save_and_repeat_freeze(self):
        a = 'account2'; self.quiet(a)
        self.flag(a, 'exploration_timer', {'running': True, 'remaining': 600, 'flow_at': self.now - 900, 'repeat': False})
        self.assertIn('exploration', self.due(a))
        self.flag(a, 'exploration_timer', {'running': True, 'remaining': 600, 'flow_at': self.now - 900, 'repeat': True})
        self.assertNotIn('exploration', self.due(a))          # the game timer does not run during a repeat battle

    def test_boss_two_hours_unavailable_and_auto_off(self):
        a = 'account1'; self.quiet(a)
        self.flag(a, 'world_boss_daily', {'day': rc.kst_day(self.now), 'played': 1})
        self.flag(a, 'world_boss_check_at', self.now - 1.5 * HOUR)
        self.assertNotIn('world_boss', self.due(a))
        self.flag(a, 'world_boss_check_at', self.now - 2 * HOUR - 1)
        self.assertEqual(self.due(a)['world_boss'], '월드보스 1/3')
        self.flag(a, 'world_boss_available_at', {'at': self.now + 600, 'reason': 'not_spawned'})
        self.assertNotIn('world_boss', self.due(a))
        self.flag(a, 'world_boss_available_at', {})
        self.flag(a, 'world_boss_auto', False)
        self.assertNotIn('world_boss', self.due(a))

    def test_same_reason_once_an_hour_and_no_target_no_exploration(self):
        a = 'account3'; self.quiet(a)
        self.flag(a, 'exploration_timer', {'complete': True})
        self.assertIn('exploration', self.due(a))
        self.assertNotIn('exploration', self.due(a, {'exploration': self.now - 1800}))
        self.assertIn('exploration', self.due(a, {'exploration': self.now - HOUR - 1}))
        self.cfg.write_text(json.dumps({'mode': 'live', 'accounts': [{'id': a, 'exploration': {}}]}), encoding='utf8')
        self.assertNotIn('exploration', self.due(a))

    def test_done_waits_for_the_exploration_task_and_a_fresh_start(self):
        a = 'account2'; self.quiet(a); since = self.now
        self.flag(a, 'exploration_timer', {'complete': True})
        self.assertFalse(self.done(a, ['exploration'], since, since + 60))          # at least 2 minutes
        self.flag(a, 'exploration_task', {'enabled': True, 'started': since + 70})
        self.assertFalse(self.done(a, ['exploration'], since, since + 300))         # still in the window
        self.flag(a, 'exploration_task', {'enabled': False, 'finished': since + 400})
        self.flag(a, 'exploration_timer', {'running': True, 'remaining': 8 * HOUR, 'flow_at': since + 400,
                                           'read_at': since + 400, 'source': 'start'})
        self.assertTrue(self.done(a, ['exploration'], since, since + 420))
        self.assertTrue(self.done(a, ['exploration'], since + 1000, since + 1000 + rc.MAX_WAIT))   # time limit

    def test_done_never_returns_in_the_middle_of_a_world_boss_run(self):
        a = 'account2'; self.quiet(a); since = self.now
        self.flag(a, 'world_boss_daily', {'day': rc.kst_day(self.now), 'played': 0})
        self.flag(a, 'world_boss_check_at', since - 3 * HOUR)
        self.assertFalse(self.done(a, ['world_boss'], since, since + 200))          # not started yet
        self.flag(a, 'world_boss_check_at', since + 150)                             # 2-hour check began
        self.assertFalse(self.done(a, ['world_boss'], since, since + 200))          # entry not started yet
        self.flag(a, 'world_boss_task', {'enabled': True, 'started': since + 160})
        self.assertFalse(self.done(a, ['world_boss'], since, since + 600))
        self.flag(a, 'world_boss_task', {'enabled': False, 'started': since + 160, 'finished': since + 900})
        self.flag(a, 'world_boss_daily', {'day': rc.kst_day(self.now), 'played': 3})
        self.assertTrue(self.done(a, ['world_boss'], since, since + 910))

    def test_unreadable_flags_are_safe(self):
        a = 'account1'
        self.flag(a, 'exploration_timer', 'garbage')
        self.flag(a, 'world_boss_daily', 'garbage')
        self.flag(a, 'world_boss_auto', True)
        self.assertIn('exploration', self.due(a))


if __name__ == '__main__':
    unittest.main()
