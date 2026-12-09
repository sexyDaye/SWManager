"""2026-11-19 21:50 account1: '전체 일반아레나 시작' failed at once for account1.

A World Boss RESULT screen (unknown) had paused the account; the Arena request
answered "날개소모를 시작할 게임 화면 확인이 필요합니다" and was dropped, although
the village came back 42 s later. Remote requests now wait (max 10 min) for a
village/dungeon frame and start then.
"""
import time
import unittest

import test_safety as fixture
from swmanager.vision import Observation

ACCOUNTS = ('account1', 'account2', 'account3')
HOME = Observation('dungeon_home', {'menu': 'basic', 'wings': 2, 'energy': 5}, {})


class DeferredArenaRequest(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def worker(self, account):
        w, adb, rec = self.f.worker(account)
        rec.observation = Observation('unknown', {}, {})
        results = []
        return w, rec, results, (lambda cid, status, detail: results.append((cid, status, detail)))

    def test_unknown_screen_pause_keeps_the_request_and_starts_on_home_all_accounts(self):
        for account in ACCOUNTS:
            w, rec, results, cb = self.worker(account)
            w.pause('unknown_screen_persisted')
            w.start_remote('cmd-' + account, 'arena', cb)
            a = w.arena_cycle
            self.assertIsNone(a.request, account); self.assertEqual(a.deferred['id'], 'cmd-' + account)
            self.assertEqual(results, [])
            a.poll_deferred()                                   # still paused: waits
            self.assertIsNotNone(a.deferred)
            w.resume(); w.streak = 2
            self.assertFalse(a.poll_deferred(Observation('wb_result', {}, {})))
            self.assertTrue(a.poll_deferred(HOME), account)
            self.assertIsNone(a.deferred); self.assertEqual(a.request['id'], 'cmd-' + account)
            self.assertEqual(results, [])

    def test_unstable_home_frame_waits_for_the_second_frame(self):
        w, rec, results, cb = self.worker('account1')
        w.start_remote('c1', 'arena', cb)
        w.streak = 1
        self.assertFalse(w.arena_cycle.poll_deferred(HOME))
        w.streak = 2
        self.assertTrue(w.arena_cycle.poll_deferred(HOME))

    def test_waiting_request_expires_after_ten_minutes_with_a_reason(self):
        for account in ACCOUNTS:
            w, rec, results, cb = self.worker(account)
            w.start_remote('c-' + account, 'arena', cb)
            w.arena_cycle.deferred['until'] = time.monotonic() - 1
            w.arena_cycle.poll_deferred(HOME)
            self.assertIsNone(w.arena_cycle.deferred)
            self.assertEqual(results[0][1], 'failed'); self.assertIn('10분', results[0][2])

    def test_user_pause_cancels_but_screen_pause_keeps_the_waiting_request(self):
        w, rec, results, cb = self.worker('account2')
        w.start_remote('c2', 'arena', cb)
        w.pause('unknown_screen_persisted')
        self.assertIsNotNone(w.arena_cycle.deferred); self.assertEqual(results, [])
        w.pause('user_pause')
        self.assertIsNone(w.arena_cycle.deferred); self.assertEqual(results[0][1], 'failed')

    def test_second_request_while_waiting_is_refused(self):
        w, rec, results, cb = self.worker('account3')
        w.start_remote('c3', 'arena', cb)
        with self.assertRaises(ValueError):
            w.arena_cycle.start_request('other', cb, defer=True)

    def test_home_screen_starts_at_once_as_before(self):
        for account in ACCOUNTS:
            w, rec, results, cb = self.worker(account)
            rec.observation = HOME
            w.start_remote('h-' + account, 'arena', cb)
            self.assertEqual(w.arena_cycle.request['id'], 'h-' + account)
            self.assertIsNone(w.arena_cycle.deferred)

    def test_internal_callers_without_defer_still_get_the_error(self):
        w, rec, results, cb = self.worker('account1')
        with self.assertRaises(ValueError):
            w.arena_cycle.start_request('morning-arena', cb)
        self.assertIsNone(w.arena_cycle.deferred)

    def test_worker_tick_starts_the_waiting_request(self):
        w, rec, results, cb = self.worker('account1')
        w.start_remote('t1', 'arena', cb)
        rec.observation = HOME
        for t in (0, .1, .2):
            w.tick(t)
        self.assertIsNone(w.arena_cycle.deferred)
        self.assertEqual((w.arena_cycle.request or {}).get('id'), 't1')


if __name__ == '__main__':
    unittest.main()
