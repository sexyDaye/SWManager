"""2026-11-19 08:09: PC boot with all accounts left in a challenge (all accounts).

1. Morning startup must boot MuMu and log in even when manual_pause is
   'challenge_owned' (login only; the pause/ownership stays).
2. The challenge restore waits for MuMu/game startup instead of stopping.
"""
import tempfile, threading, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_daily_startup_20261117 as fixture
from rta_local.device import DeviceError
from swmanager.challenge import ChallengeService, Stopped


class BootWithChallenge(unittest.TestCase):
    def setUp(self):
        self.base = fixture.DailyStartupTests(); self.base.setUp(); self.addCleanup(self.base.doCleanups)
        self.s = self.base.service; self.s.settings['prepare_while_paused'] = True
        for w in self.base.workers:
            w.store.flag(w.id, 'manual_pause', 'challenge_owned'); w.paused.set(); w.reason = 'challenge_owned'

    def test_all_accounts_boot_and_login_keeping_challenge_ownership(self):
        with patch('swmanager.startup_login.run') as login:
            for w in self.base.workers:
                self.assertEqual(self.s.blocked(w, for_login=True), '')
                self.s.prepare(w, '2026-11-19')
                self.assertEqual(w.daily_startup['phase'], 'ready_paused', w.id)
                self.assertEqual(w.store.flag(w.id, 'manual_pause'), 'challenge_owned')
                self.assertTrue(w.paused.is_set())
        self.assertEqual(self.base.launcher.prepare_android.call_count, 3)
        self.assertEqual(login.call_count, 3)

    def test_running_game_with_live_challenge_skips_the_login_wait(self):
        self.base.launcher.last_open_launched = False
        with patch('swmanager.startup_login.run') as login:
            for w in self.base.workers:
                self.s.prepare(w, '2026-11-19')
                self.assertEqual(w.daily_startup['phase'], 'ready_paused')
                self.assertFalse(w.boot_preparing)
            login.assert_not_called()

    def test_running_game_without_pause_skips_login_and_manages_at_once(self):
        self.base.launcher.last_open_launched = False
        with patch('swmanager.startup_login.run') as login:
            for w in self.base.workers:
                w.store.flag(w.id, 'manual_pause', False); w.paused.clear(); w.reason = ''
                self.s.prepare(w, '2026-11-19')
                self.assertEqual(w.daily_startup['phase'], 'game_wait', w.id)
                self.assertFalse(w.boot_preparing)
            login.assert_not_called()

    def test_launched_game_still_runs_the_login_flow(self):
        self.base.launcher.last_open_launched = True
        with patch('swmanager.startup_login.run') as login:
            w = self.base.workers[0]; w.store.flag(w.id, 'manual_pause', False); w.paused.clear(); w.reason = ''
            self.s.prepare(w, '2026-11-19')
            login.assert_called_once()

    def test_other_pause_reasons_unchanged(self):
        w = self.base.workers[0]
        w.store.flag(w.id, 'manual_pause', 'something_else')
        self.assertEqual(self.s.blocked(w, for_login=True), '사용자 일시정지 유지')


class DeviceWait(unittest.TestCase):
    def service(self, account):
        flags = {}
        store = SimpleNamespace(flag=lambda a, n, v=None: flags.__setitem__((a, n), v) if v is not None else flags.get((a, n)),
                                unresolved=lambda a: [])
        w = SimpleNamespace(id=account, name=account, store=store, stop=threading.Event(), boot_preparing=False)
        s = ChallengeService.__new__(ChallengeService)
        s.w = w; s.task = {'enabled': True}; s.abort = threading.Event(); s.path = Path('x'); s.save = Mock()
        s.frame = Mock()
        store.flag(account, 'manual_pause', 'challenge_owned')
        return w, s

    def test_missing_device_waits_for_startup_then_connects_all_accounts(self):
        for account in ('account1', 'account2', 'account3'):
            w, s = self.service(account)
            calls = []
            runner = Mock(side_effect=lambda *a, **k: (_ for _ in ()).throw(DeviceError('MuMu device command failed'))
                          if len(calls.append(1) or calls) < 3 else 'runner')
            waits = []
            def wait(seconds):
                waits.append(seconds)
                # booting MuMu during the second wait, done afterwards
                w.boot_preparing = len(waits) == 1
            s.abort.wait = wait
            self.assertEqual(s.connect_runner(runner, Path('.'), Mock()), 'runner')
            self.assertEqual(s.task['phase'], 'device_wait')
            self.assertEqual(len(calls), 3)          # no connect attempt while boot_preparing

    def test_ownership_change_or_shutdown_ends_the_wait(self):
        w, s = self.service('account2')
        runner = Mock(side_effect=DeviceError('x')); s.abort.wait = Mock()
        w.store.flag('account2', 'manual_pause', 'user_pause')
        with self.assertRaises(Stopped): s.connect_runner(runner, Path('.'), Mock())
        w, s = self.service('account3'); s.abort.set()
        with self.assertRaises(Stopped): s.connect_runner(Mock(side_effect=DeviceError('x')), Path('.'), Mock())

    def test_deadline_reports_the_device_error(self):
        w, s = self.service('account1'); s.DEVICE_WAIT_SECONDS = -1; s.abort.wait = Mock()
        with self.assertRaises(DeviceError): s.connect_runner(Mock(side_effect=DeviceError('x')), Path('.'), Mock())


class StaleMatchAfterBoot(unittest.TestCase):
    """A match cut off by a PC shutdown must not keep the account owned."""
    def runner(self, frames, account, route_action, allow=False):
        from rta_challenge import runtime
        from rta_challenge.session import Session
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        r = runtime.Runner.__new__(runtime.Runner)
        r.session = Session(Path(tmp.name) / 's.json', account, None)
        r.session.reserve(lives=2); r.session.data['current']['entered'] = True
        r.entry = SimpleNamespace(describe=lambda im: {'action': route_action, 'xy': [1, 2]} if route_action else None)
        r.owner = SimpleNamespace(check=lambda: None, allow_queue=lambda: allow)
        r.started = time.monotonic(); r.last_progress = r.started; r.last_stage = None; r.entry_gate = None; r.navigate_since = None
        r.evidence = Mock(); r.context = SimpleNamespace(data={'selection': {'token': 'old'}})
        r.reader = SimpleNamespace(combat=True, last_stage='animation')
        r.planner = SimpleNamespace(choose=lambda f: None)
        it = iter(frames)
        def capture():
            f = next(it, StopIteration)
            if f is StopIteration: raise KeyboardInterrupt
            return None, time.monotonic(), dict(f)
        r.capture = capture; r.send = Mock(return_value=True)
        return r, runtime

    def test_village_after_boot_retires_saved_match_and_releases_for_queued_request(self):
        for account in ('account1', 'account2', 'account3'):
            frame = {'stage': 'turn_pending', 'stage_id': 'turn:170', 'verified': False}
            r, runtime = self.runner([frame, frame, frame], account, 'rta_open_world', allow=False)
            with patch.object(runtime.time, 'sleep'):
                r.run()              # returns: queued request (stop_requested) takes over
            self.assertIsNone(r.session.data['current'])
            self.assertEqual(r.session.data['interrupted_matches'][0]['retired'], 'outside_match_screen')
            self.assertEqual(len(r.session.data['matches']), 0)       # never counted as a result
            self.assertFalse(r.reader.combat); r.send.assert_not_called()
            r.evidence.assert_any_call(None, frame, 'stale_match_retired')

    def test_single_frame_or_battle_screen_keeps_the_match(self):
        frame = {'stage': 'animation', 'stage_id': 'wait:5', 'verified': True}
        r, runtime = self.runner([frame], 'account2', 'rta_open_world')
        with patch.object(runtime.time, 'sleep'), self.assertRaises(KeyboardInterrupt): r.run()
        self.assertIsNotNone(r.session.data['current'])
        r, runtime = self.runner([frame, frame, frame], 'account3', None)
        with patch.object(runtime.time, 'sleep'), self.assertRaises(KeyboardInterrupt): r.run()
        self.assertIsNotNone(r.session.data['current'])


class OldSavedMatch(unittest.TestCase):
    def runner(self, account):
        from rta_challenge import runtime
        from rta_challenge.session import Session
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        r = runtime.Runner.__new__(runtime.Runner)
        r.session = Session(Path(tmp.name) / 's.json', account, None)
        return r

    def test_match_saved_before_shutdown_is_retired_all_accounts(self):
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo
        for account in ('account1', 'account2', 'account3'):
            r = self.runner(account)
            r.session.data['matches'] = [{'id': 'm0', 'result': 'defeat',
                                          'ended': (datetime.now(ZoneInfo('Asia/Seoul')) - timedelta(hours=8)).isoformat()}]
            r.session.data.update(current={'id': 'old', 'day': '2026-11-19'}, phase='in_match', reader_state={'own_turn': True})
            self.assertTrue(r.retire_old_saved_match())
            self.assertIsNone(r.session.data['current']); self.assertEqual(r.session.data['phase'], 'ready')
            self.assertEqual(r.session.data['interrupted_matches'][0]['retired'], 'saved_match_too_old')
            self.assertEqual(len(r.session.data['matches']), 1); self.assertNotIn('reader_state', r.session.data)

    def test_recent_or_undated_match_is_kept(self):
        import time as clock
        r = self.runner('account2'); r.session.reserve(lives=3)
        self.assertIn('reserved_at', r.session.data['current'])
        self.assertFalse(r.retire_old_saved_match()); self.assertIsNotNone(r.session.data['current'])
        r = self.runner('account3'); r.session.data.update(current={'id': 'x'}, phase='in_match')
        self.assertFalse(r.retire_old_saved_match())          # no timestamp at all: never guessed
        r = self.runner('account1'); r.session.reserve(lives=1)
        r.session.data['current']['reserved_at'] = clock.time() - 41 * 60
        self.assertTrue(r.retire_old_saved_match())


if __name__ == '__main__':
    unittest.main()
