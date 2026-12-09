"""2026-11-20 12:59 account3 (all accounts): challenge left idle on a 6-win run end.

1. The buttonless run-end overlay of a 6-win run has a GOLD crest. The crest
   anchor was a white mask of the silver 1-win reference (0.40 < 0.86), the
   overlay was read as a turn wait and the challenge stopped after 180 s.
   The statue inside the crest is the grade-independent anchor now.
2. An error stop ('attention') kept the account owned and idle until a restart
   or a new request. It now retries like a restart restore (3 times in 30 min),
   then leaves the challenge and resumes normal management.
"""
import tempfile, threading, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from rta_challenge.runtime import ChallengeVision
from swmanager.challenge import ChallengeService, Stopped

ROOT = Path(__file__).resolve().parents[1]
E = ROOT / 'evidence/challenge-run-end-20261120'
ACCOUNTS = ('account1', 'account2', 'account3')


class GoldCrestRunEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = ChallengeVision(ROOT)

    def test_six_win_gold_crest_run_end_is_read(self):
        for name in ('run-end-6win-a-account3.jpg', 'run-end-6win-b-account3.jpg'):
            f = self.v.run_end(Image.open(E / name))
            self.assertIsNotNone(f, name)
            self.assertEqual(f['stage'], 'challenge_run_end'); self.assertEqual(f['result'], 'defeat')
            self.assertIn('close_run_end', f['controls'])

    def test_silver_reference_still_read(self):
        self.assertIsNotNone(self.v.run_end(Image.open(ROOT / 'profiles/templates/challenge/run-end-reference.png')))

    def test_result_and_turn_frames_are_not_run_end(self):
        for name in ('result-defeat-or-win-account2.jpg', 'turn-account1.jpg'):
            self.assertIsNone(self.v.run_end(Image.open(E / name)), name)

    def test_statue_alone_is_not_enough(self):
        # Statue copied onto a turn frame without the '챌린지 도전 종료' banner.
        turn = Image.open(E / 'turn-account1.jpg').convert('RGB')
        gold = Image.open(E / 'run-end-6win-a-account3.jpg').convert('RGB')
        box = (700, 280, 1220, 560)
        turn.paste(gold.crop(box), box)
        self.assertIsNone(self.v.run_end(turn))


class AttentionRetry(unittest.TestCase):
    def service(self, account):
        flags = {}
        store = SimpleNamespace(flag=lambda a, n, v=None: flags.__setitem__((a, n), v) if v is not None else flags.get((a, n)),
                                unresolved=lambda a: [])
        data = Path(tempfile.mkdtemp())
        w = SimpleNamespace(id=account, name=account, store=store, operation=None, stop=threading.Event(),
                            emergency=threading.Event(), control=threading.RLock(), paused=threading.Event(),
                            cfg={'data_dir': str(data), '_config_path': str(ROOT / 'manager-config.json')},
                            resume=Mock(), pause=Mock(), start_remote=Mock())
        s = ChallengeService.__new__(ChallengeService)
        s.w = w; s.task = {'enabled': True, 'phase': 'starting'}; s.thread = None; s.next_request = None
        s.abort = threading.Event(); s.save = Mock(); s.manager = None
        s.ATTENTION_RETRY_SECONDS = 0.01
        store.flag(account, 'manual_pause', 'challenge_owned')
        self.addCleanup(s.abort.set)
        return w, s

    def fail(self, s, exc):
        with patch.object(s, 'connect_runner', side_effect=exc):
            s.run()

    def wait(self, mock):
        deadline = time.monotonic() + 2
        while not mock.called and time.monotonic() < deadline:time.sleep(.01)

    def test_error_stop_retries_like_restart_for_all_accounts(self):
        for account in ACCOUNTS:
            w, s = self.service(account)
            with patch.object(s, 'activate') as activate, patch.object(s, 'release_stale') as release:
                self.fail(s, RuntimeError('챌린지 미확인 화면: 입력 중단'))
                self.assertEqual(s.task['phase'], 'attention')
                self.wait(activate)
            activate.assert_called_once_with(restoring=True); release.assert_not_called()
            self.assertEqual(w.store.flag(account, 'manual_pause'), 'challenge_owned')

    def test_fourth_error_in_30_minutes_returns_to_normal_management(self):
        for account in ACCOUNTS:
            w, s = self.service(account); s.retries = [time.time() - 60] * 3
            with patch.object(s, 'activate') as activate, patch.object(s, 'release_stale') as release:
                self.fail(s, RuntimeError('x'))
                self.wait(release)
            release.assert_called_once_with(); activate.assert_not_called()

    def test_old_errors_do_not_count(self):
        w, s = self.service('account2'); s.retries = [time.time() - 3600] * 3
        with patch.object(s, 'activate') as activate, patch.object(s, 'release_stale') as release:
            self.fail(s, RuntimeError('x')); self.wait(activate)
        activate.assert_called_once_with(restoring=True); release.assert_not_called()

    def test_user_stop_and_emergency_do_not_retry(self):
        for account in ACCOUNTS:
            w, s = self.service(account)
            with patch.object(s, 'activate') as activate, patch.object(s, 'release_stale') as release:
                self.fail(s, Stopped('사용자 정지 또는 입력 소유권 변경'))
                time.sleep(.1)
            activate.assert_not_called(); release.assert_not_called()
            w, s = self.service(account)
            with patch.object(s, 'activate') as activate:
                def boom(*a):
                    w.emergency.set(); raise RuntimeError('x')
                with patch.object(s, 'connect_runner', side_effect=boom):s.run()
                time.sleep(.1)
            activate.assert_not_called()

    def test_user_takes_over_before_the_retry(self):
        w, s = self.service('account1')
        s.ATTENTION_RETRY_SECONDS = 0.2
        with patch.object(s, 'activate') as activate:
            self.fail(s, RuntimeError('x'))
            w.store.flag('account1', 'manual_pause', 'user_pause')
            time.sleep(.4)
        activate.assert_not_called()


class StopReturnsToManagement(AttentionRetry):
    """2026-11-20 14:31 사용자: '전체 중지' left accounts paused on the World Arena entry screen."""

    def test_stop_after_match_resumes_normal_management_all_accounts(self):
        for account in ACCOUNTS:
            w, s = self.service(account); s.task['stop_requested'] = True
            runner = Mock(); runner.exhausted = False
            with patch.object(s, 'connect_runner', return_value=runner):
                s.run()
            self.assertEqual(s.task['phase'], 'stopped'); self.assertFalse(s.task['enabled'])
            self.assertFalse(w.store.flag(account, 'manual_pause'))
            w.resume.assert_called_once_with(); w.pause.assert_not_called()

    def test_stop_with_left_over_ownership_closes_screens_then_resumes(self):
        for account in ACCOUNTS:
            w, s = self.service(account); s.task = {'enabled': True, 'phase': 'attention'}
            with patch.object(s, 'release_stale') as release:
                s.stop()
            release.assert_called_once_with(); w.pause.assert_not_called()

    def test_stop_during_emergency_keeps_pause(self):
        w, s = self.service('account1'); w.emergency.set()
        with patch.object(s, 'release_stale') as release:
            s.stop()
        release.assert_not_called()


class QaYieldsToManager(unittest.TestCase):
    def test_full_qa_runs_at_idle_priority(self):
        text = (ROOT / 'tools/run_full_qa.py').read_text(encoding='utf8')
        self.assertIn('IDLE_PRIORITY_CLASS', text); self.assertIn('creationflags=flags', text)


if __name__ == '__main__':
    unittest.main()


class HangWatch(unittest.TestCase):
    def worker(self, account, seen):
        flags = {}
        store = SimpleNamespace(flag=lambda a, n, v=None: flags.get((a, n)))
        return SimpleNamespace(id=account, store=store, paused=threading.Event(), stop=threading.Event(),
                               emergency=threading.Event(), challenge=None, boot_preparing=False, last_seen=seen, state='x')

    def test_stale_unpaused_worker_dumps_stacks_all_accounts(self):
        from swmanager import hang_watch
        now = time.time(); folder = Path(tempfile.mkdtemp())
        for account in ACCOUNTS:
            w = self.worker(account, now - 300)
            self.assertTrue(hang_watch.stale(w, now))
            text = hang_watch.dump(folder, w, now).read_text(encoding='utf8')
            self.assertIn('last_seen 300s', text); self.assertIn('thread 0x', text); self.assertIn('in dump', text)

    def test_recent_or_paused_worker_is_not_stale(self):
        from swmanager import hang_watch
        now = time.time()
        self.assertFalse(hang_watch.stale(self.worker('account1', now - 10), now))
        w = self.worker('account2', now - 300); w.paused.set()
        self.assertFalse(hang_watch.stale(w, now))


class ChallengeUsesRenderer(unittest.TestCase):
    """2026-11-20 14:25-14:50: ADB screencap 0.36-0.74 s vs renderer 0.016 s under 100 % CPU."""

    def device(self):
        from rta_challenge.runtime import RendererDevice
        d = RendererDevice.__new__(RendererDevice)
        d.stop = threading.Event(); d.check_binding = Mock()
        return d

    def test_renderer_frame_is_used_for_all_accounts(self):
        from rta_local.device import MuMuDevice
        for account in ACCOUNTS:
            d = self.device(); frame = (Image.new('RGB', (1920, 1080)), 1.0, 1.01)
            d.renderer = Mock(); d.renderer.read.return_value = frame
            with patch.object(MuMuDevice, '_read_frame', return_value='adb') as adb:
                self.assertIs(d._read_frame(), frame)
            adb.assert_not_called(); d.check_binding.assert_called_once_with()

    def test_busy_or_missing_renderer_falls_back_to_adb(self):
        from rta_local.device import MuMuDevice
        d = self.device(); d.renderer = Mock(); d.renderer.read.return_value = None
        with patch.object(MuMuDevice, '_read_frame', return_value='adb'):
            self.assertEqual(d._read_frame(), 'adb')
        d = self.device(); d.renderer = None
        with patch.object(MuMuDevice, '_read_frame', return_value='adb'):
            self.assertEqual(d._read_frame(), 'adb')

    def test_managed_runner_gets_the_manager_device_renderer(self):
        text = (ROOT / 'swmanager/challenge.py').read_text(encoding='utf8')
        self.assertIn("renderer=getattr(getattr(w,'device',None),'renderer',None)", text)
