"""2026-12-10 08:35~08:37: the game crashed on all three accounts (AppGuard NoSuchFieldError, logcat) and the
Android home stayed in front; stall recovery waited 10 minutes per account. Now a paused account whose game is
positively not in front restarts after 60 s (same guards and daily budget)."""
import time
import unittest
from types import SimpleNamespace

from swmanager import stall_recovery as sr
from test_stall_recovery_20261209 import Base, worker

PKG = 'com.com2us.smon.normal.freefull.google.kr.android.common'
HOME = '  topResumedActivity=ActivityRecord{ac5c474 u0 app.lawnchair/.LawnchairLauncher t2}'
GAME = '  topResumedActivity=ActivityRecord{1 u0 %s/.SubActivity t9}' % PKG


class GameGone(Base):
    def watch_with(self, w, screen):
        watch = self.watch(w)
        calls = []

        def adb(account, args, timeout=15, allowed_codes=(0,)):
            calls.append(args)
            if screen is None:
                raise RuntimeError('offline')
            return 'x\n' + screen + '\n'
        watch.manager.daily_startup = SimpleNamespace(launcher=SimpleNamespace(
            resolve_game=lambda account: (PKG, PKG + '/.Main'), adb_command=adb), busy=set())
        return watch, calls

    def paused(self, w, seconds, now):
        w.history.append((now - seconds, '정지: ' + w.reason))

    def test_every_account_restarts_after_a_minute_when_home_is_in_front(self):
        for account in ('account1', 'account2', 'account3'):
            for reason in ('unknown_screen_persisted', 'exploration_screen_unverified'):
                with self.subTest(account=account, reason=reason):
                    self.started = []; self.tmp = __import__('tempfile').mkdtemp()   # own restart budget
                    w = worker(reason); w.id = account; now = time.time()
                    watch, _ = self.watch_with(w, HOME)
                    self.paused(w, 90, now)
                    self.assertEqual(watch.check(w, now), 'restart')
                    self.assertEqual(self.started[0][0], account)

    def test_game_in_front_or_unknown_waits_ten_minutes(self):
        for screen in (GAME, None, ''):
            with self.subTest(screen=screen):
                w = worker(); now = time.time()
                watch, _ = self.watch_with(w, screen)
                self.paused(w, 120, now)
                self.assertIsNone(watch.check(w, now))
        self.assertEqual(self.started, [])

    def test_not_before_a_minute_and_guards_still_apply(self):
        w = worker(); now = time.time()
        watch, calls = self.watch_with(w, HOME)
        self.paused(w, 30, now)
        self.assertIsNone(watch.check(w, now))
        self.assertEqual(calls, [])
        for setup in ('manual', 'operation', 'reason'):
            w = worker('sale_result_uncertain:x' if setup == 'reason' else 'unknown_screen_persisted'); now = time.time()
            watch, _ = self.watch_with(w, HOME)
            if setup == 'manual': w.store.flags['manual_pause'] = 'user_pause'
            if setup == 'operation': w.operation = 'op1'
            self.paused(w, 120, now)
            self.assertIsNone(watch.check(w, now), setup)
        self.assertEqual(self.started, [])


if __name__ == '__main__':
    unittest.main()
