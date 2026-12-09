"""2026-11-19 17:40: challenge 'all start' behaviors and today's attempts used up (all accounts)."""
import json, tempfile, threading, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from PIL import Image

import test_safety as safety
from rta_challenge import runtime
from rta_challenge.notices import classify
from rta_challenge.session import Session
from swmanager.challenge import ChallengeService
from swmanager.vision import Observation

ROOT = Path(__file__).resolve().parents[1]
ACCOUNTS = ('account1', 'account2', 'account3')


def line(text, x, y, w=200, h=30):
    return {'text': text, 'words': [{'x': x, 'y': y, 'width': w, 'height': h}]}


class QuotaDialog(unittest.TestCase):
    def test_real_wording_without_challenge_word_is_exhausted(self):
        lines = [line('WORLD ARENA Challenge Battle', 220, 40), line('오늘 도전 가능 횟수를 모두 사용하였습니다.', 280, 205, 440),
                 line('확인', 475, 325, 50)]
        f = classify(lines)
        self.assertEqual(f['stage'], 'challenge_exhausted')
        self.assertEqual(f['controls']['confirm_quota'], [500.0, 340.0])

    def test_lobby_text_alone_is_not_exhausted(self):
        self.assertIsNone(classify([line('모든 선택이 곧 전략이 된다. 챌린지 배틀!', 230, 90), line('경기 시작', 680, 470)]))


class Harness(unittest.TestCase):
    def runner(self, frames, account):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        r = runtime.Runner.__new__(runtime.Runner)
        r.session = Session(Path(tmp.name) / 's.json', account, None)
        r.entry = SimpleNamespace(describe=lambda im: None)
        r.owner = SimpleNamespace(check=lambda: None, allow_queue=lambda: True)
        r.started = time.monotonic() - 10; r.last_progress = time.monotonic(); r.last_stage = None
        r.entry_gate = None; r.navigate_since = None
        r.evidence = Mock(); r.context = SimpleNamespace(data={'selection': None})
        r.reader = SimpleNamespace(combat=False, last_stage=None)
        r.planner = SimpleNamespace(choose=lambda f: None)
        it = iter(frames)
        def capture():
            f = next(it, StopIteration)
            if f is StopIteration: raise KeyboardInterrupt
            return None, time.monotonic(), dict(f)
        r.capture = capture; r.send = Mock(return_value=True)
        return r


EXHAUSTED = {'stage': 'challenge_exhausted', 'verified': True, 'text': '오늘도전가능횟수를모두사용하였습니다.',
             'controls': {'confirm_quota': [960, 650]}}
LOBBY = {'stage': 'challenge_lobby', 'verified': True, 'lives': 0, 'zero_streak': True, 'close_point': [1718, 60], 'point': [1488, 922]}


class ExhaustedRun(Harness):
    def test_confirm_leave_and_end_for_today_all_accounts(self):
        for account in ACCOUNTS:
            r = self.runner([EXHAUSTED, LOBBY, LOBBY, {'stage': 'lobby', 'verified': True}], account)
            with patch.object(runtime.time, 'sleep'): r.run()
            sent = [c.args[0][0] for c in r.send.call_args_list]
            self.assertEqual(sent, ['confirm_quota', 'leave_challenge'], account)
            self.assertTrue(r.exhausted); self.assertEqual(r.session.data['phase'], 'ready')
            self.assertIn('exhausted_day', r.session.data)
            self.assertNotIn('challenge_queue', sent)


class QueueTimeoutWaitsForNotice(Harness):
    def test_old_queue_does_not_stop_while_quota_ocr_runs(self):
        for account in ACCOUNTS:
            r = self.runner([LOBBY, LOBBY], account)
            r.session.reserve(lives=None)
            r.session.data['pending'] = {'action': ['challenge_queue', None], 'at': time.monotonic() - 500, 'stage_id': 'challenge_lobby', 'match_id': None}
            r.notices = SimpleNamespace(job=object(), started=time.monotonic())
            with patch.object(runtime.time, 'sleep'), self.assertRaises(KeyboardInterrupt): r.run()
            r.notices = SimpleNamespace(job=None, started=time.monotonic() - 60)
            r.capture = self.runner([LOBBY], account).capture
            with patch.object(runtime.time, 'sleep'), self.assertRaises(RuntimeError): r.run()


class ServiceEndsExhausted(unittest.TestCase):
    def test_ownership_released_and_message_sent(self):
        for account in ACCOUNTS:
            flags = {}
            store = SimpleNamespace(flag=lambda a, n, v=None: flags.__setitem__((a, n), json.loads(json.dumps(v))) if v is not None else flags.get((a, n)),
                                    unresolved=lambda a: [], event=Mock(return_value=7))
            w = SimpleNamespace(id=account, name=account, store=store, stop=threading.Event(), emergency=threading.Event(),
                                control=threading.RLock(), cfg={'data_dir': tempfile.gettempdir(), '_config_path': str(ROOT / 'manager-config.json')},
                                resume=Mock(), pause=Mock(), start_remote=Mock(), notifier=Mock())
            s = ChallengeService.__new__(ChallengeService)
            s.w = w; s.task = {'enabled': True}; s.next_request = None; s.abort = threading.Event(); s.save = Mock()
            store.flag(account, 'manual_pause', 'challenge_owned')
            runner = SimpleNamespace(run=lambda x: None, exhausted=True)
            with patch.object(s, 'connect_runner', return_value=runner), patch('rta_local.entry.LobbyEntry'):
                s.run()
            self.assertEqual(s.task['phase'], 'exhausted'); self.assertFalse(s.task['enabled'])
            self.assertFalse(store.flag(account, 'manual_pause')); w.resume.assert_called_once()
            data = w.notifier.submit.call_args.args[2]
            self.assertEqual(data['reason'], 'challenge_exhausted')
            from swmanager.reports import pause_text
            self.assertIn('도전 횟수를 모두 사용', pause_text(data, account))
            self.assertIn('붉은 번개', pause_text(data, account))


class EnterKeepsBattleRunning(unittest.TestCase):
    def test_running_repeat_or_inferas_is_not_stopped(self):
        for account in ACCOUNTS:
            for state in ('running', 'dimension_running'):
                flags = {}
                store = SimpleNamespace(flag=lambda a, n, v=None: flags.__setitem__((a, n), v) if v is not None else flags.get((a, n)),
                                        unresolved=lambda a: [])
                w = SimpleNamespace(id=account, name=account, store=store, operation=None, state=state, stop=threading.Event(),
                                    emergency=threading.Event(), control=threading.RLock(), world_cycle=None,
                                    cfg={'data_dir': tempfile.gettempdir(), '_config_path': str(ROOT / 'manager-config.json'), 'input_backend': 'mumu_direct'},
                                    device=SimpleNamespace(observe=lambda: Image.new('RGB', (1920, 1080), 'black')),
                                    start_remote=Mock(), dimension_cycle=SimpleNamespace(active=False))
                s = ChallengeService.__new__(ChallengeService)
                s.w = w; s.task = {}; s.next_request = None; s.thread = None; s.save = Mock()
                with patch.object(s, 'activate') as activate:
                    s.request('cid', Mock())
                activate.assert_called_once(); w.start_remote.assert_not_called()


class ExplorationNeedsEnergy(unittest.TestCase):
    def test_eight_hour_start_not_pressed_below_cost_when_crystals_off(self):
        f = safety.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
        for account in ACCOUNTS:
            w, _, rec = f.worker(account)
            # 2026-12-04 14:0x the user allows an exploration IV at any time (daily limit 3): this check now
            # runs with today's limit used up; under the limit the start is pressed (test_exploration_always_20261204).
            from swmanager import crystal_policy
            w.store.flag(w.id, crystal_policy.EXPLORATION_DAILY_FLAG, {'day': crystal_policy.kst_day(), 'count': 3})
            rec.profile['size'] = [1000, 562]; c = w.exploration_cycle; c.begin(); w.streak = 2
            c.task['verified_restart_target'] = True; w.last_energy = '210'
            o = Observation('exploration_duration', {'hours': 8, 'cost': 450, 'xy': [410, 416], 'eight_xy': [672, 303],
                                                     'close_xy': [591, 416], 'eight_selected': True}, {})
            rec.observation = o; c.tick(o, 100)
            self.assertEqual(w.last_action, 'close_exploration_preparation', account)
            self.assertEqual(c.task['wait_reason'], 'crystal_spending_disabled'); self.assertEqual(c.task['needed_energy'], 450)
            w2, _, rec2 = f.worker(account); rec2.profile['size'] = [1000, 562]; c2 = w2.exploration_cycle; c2.begin(); w2.streak = 2
            c2.task['verified_restart_target'] = True; w2.last_energy = '500'
            rec2.observation = o; c2.tick(o, 100)
            self.assertEqual(w2.last_action, 'start_exploration_eight_hours')


if __name__ == '__main__':
    unittest.main()
