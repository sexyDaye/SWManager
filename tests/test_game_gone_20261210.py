"""2026-12-10 08:35~08:37: the game crashed on all three accounts (AppGuard NoSuchFieldError, logcat) and the
Android home stayed in front; stall recovery waited 10 minutes per account. User: "튕기면 인식해서 다시 켜야해요".
Now every account (paused for a whitelisted reason, or running) whose game is positively not in front on two
checks in a row is restarted, with its own budget (2 min gap, 12 a day)."""
import tempfile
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

    def twice(self, watch, w, now):
        first = watch.check(w, now - 30)
        return first, watch.check(w, now)

    def test_every_account_paused_or_running_restarts_on_the_second_check(self):
        for account in ('account1', 'account2', 'account3'):
            for paused, reason in ((True, 'unknown_screen_persisted'), (True, 'exploration_screen_unverified'),
                                   (False, '')):
                with self.subTest(account=account, paused=paused, reason=reason):
                    self.started = []; self.tmp = tempfile.mkdtemp()
                    w = worker(reason, paused=paused); w.id = account; now = time.time()
                    if paused: w.history.append((now - 40, '정지: ' + reason))
                    watch, _ = self.watch_with(w, HOME)
                    self.assertEqual(self.twice(watch, w, now), (None, 'restart'))
                    self.assertEqual(self.started[0][0], account)

    def test_game_in_front_or_no_answer_never_restarts(self):
        for screen in (GAME, None, ''):
            with self.subTest(screen=screen):
                w = worker(paused=False); now = time.time()
                watch, _ = self.watch_with(w, screen)
                self.assertEqual(self.twice(watch, w, now), (None, None))
        self.assertEqual(self.started, [])

    def test_guards_still_apply(self):
        for setup in ('manual', 'operation', 'reason', 'login', 'emergency'):
            with self.subTest(setup=setup):
                self.tmp = tempfile.mkdtemp()
                w = worker('sale_result_uncertain:x' if setup == 'reason' else 'unknown_screen_persisted'); now = time.time()
                watch, _ = self.watch_with(w, HOME)
                if setup == 'manual': w.store.flags['manual_pause'] = 'user_pause'
                if setup == 'operation': w.operation = 'op1'
                if setup == 'login': w.boot_preparing = True
                if setup == 'emergency': watch.manager.emergency.set()
                self.assertEqual(self.twice(watch, w, now), (None, None))
        self.assertEqual(self.started, [])

    def test_crash_again_after_a_restart_is_restarted_after_two_minutes(self):
        w = worker(paused=False); now = time.time()
        watch, _ = self.watch_with(w, HOME)
        self.assertEqual(self.twice(watch, w, now), (None, 'restart'))
        watch.busy.clear()
        self.assertEqual(self.twice(watch, w, now + 60), (None, None))        # 1 min later: wait
        self.assertIn('restart', self.twice(watch, w, now + 150))           # 2 min after the first: again
        # a stall restart is still possible on its own budget
        self.assertIsNone(watch.budget(w.id, now + 150))


if __name__ == '__main__':
    unittest.main()
