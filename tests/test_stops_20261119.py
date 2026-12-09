"""2026-11-19 17:05: three different stops and Kakao requests that had no effect (all accounts)."""
import json, tempfile, threading, time, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from PIL import Image

import test_safety as safety
from rta_challenge import runtime
from rta_challenge.runtime import ChallengeVision
from rta_challenge.session import Session
from swmanager.challenge import ChallengeService
from swmanager.vision import Observation
from swmanager.world_boss import WorldBossVision, day

ROOT = Path(__file__).resolve().parents[1]
QA = ROOT / 'qa-native/challenge-20261118/stops-20261119'
ACCOUNTS = ('account1', 'account2', 'account3')


class ResultCaptionWithWhiteMonster(unittest.TestCase):
    def test_account3_final_defeat_is_read(self):
        v = ChallengeVision(ROOT)
        self.assertEqual(v.result(Image.open(QA / 'account3-final-defeat-white-monster.png'))['result'], 'defeat')
        lobby = v.lobby(Image.open(QA / 'account1-lobby-zero-lives.png'))
        self.assertEqual((lobby['stage'], lobby['lives']), ('challenge_lobby', 0))


class Harness(unittest.TestCase):
    def runner(self, frames, account, *, current=False, allow=True):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        r = runtime.Runner.__new__(runtime.Runner)
        r.session = Session(Path(tmp.name) / 's.json', account, None)
        if current:
            r.session.reserve(lives=1); r.session.data['current']['entered'] = True
        r.entry = SimpleNamespace(describe=lambda im: None)
        r.owner = SimpleNamespace(check=lambda: None, allow_queue=lambda: allow)
        r.started = time.monotonic() - 10; r.last_progress = time.monotonic(); r.last_stage = None
        r.entry_gate = None; r.navigate_since = None
        r.evidence = Mock(); r.context = SimpleNamespace(data={'selection': None})
        r.reader = SimpleNamespace(combat=False, last_stage=None)
        r.planner = runtime.Planner(SimpleNamespace(controller=SimpleNamespace(data={})), r.session)
        it = iter(frames)
        def capture():
            f = next(it, StopIteration)
            if f is StopIteration: raise KeyboardInterrupt
            return None, time.monotonic(), dict(f)
        r.capture = capture; r.send = Mock(return_value=True)
        return r


RESULT = {'stage': 'result', 'stage_id': 'result', 'verified': True, 'result': 'defeat', 'match_id': 'x:past-result',
          'controls': {'close_result': [1300, 300]}}
LOBBY0 = {'stage': 'challenge_lobby', 'verified': True, 'lives': 0, 'zero_streak': True, 'close_point': [1718, 60], 'point': [1488, 922]}


class LeftoverScreens(Harness):
    def test_result_without_saved_match_is_closed_not_an_origin_error(self):
        for account in ACCOUNTS:
            r = self.runner([RESULT, RESULT], account)
            with patch.object(runtime.time, 'sleep'), self.assertRaises(KeyboardInterrupt): r.run()
            self.assertEqual(r.send.call_args.args[0], ('close_result', None))
            self.assertEqual(r.session.data['matches'], [])

    def test_zero_heart_lobby_settles_and_starts_next_run(self):
        for account in ACCOUNTS:
            r = self.runner([LOBBY0, LOBBY0], account, current=True)
            with patch.object(runtime.time, 'sleep'), self.assertRaises(KeyboardInterrupt): r.run()
            self.assertIn(r.session.data['matches'][0]['source'], {'verified_life_decrement', 'verified_lives_zero'})
            self.assertEqual(r.send.call_args.args[0], ('challenge_queue', None))
            self.assertEqual(r.session.data['pending']['action'], ['challenge_queue', None])

    def test_zero_heart_lobby_with_stop_requested_leaves(self):
        r = self.runner([LOBBY0, LOBBY0, {'stage': 'lobby', 'verified': True}], 'account1', allow=False)
        with patch.object(runtime.time, 'sleep'): r.run()
        self.assertEqual(r.send.call_args.args[0], ('leave_challenge', None))


class ExitRunKeepsClosing(Harness):
    def test_exit_run_closes_result_then_run_end_then_leaves(self):
        run_end = {'stage': 'challenge_run_end', 'stage_id': 'challenge_run_end', 'verified': True, 'result': 'defeat',
                   'controls': {'close_run_end': [1300, 300]}, 'match_id': 'x:past-result'}
        anim = {'stage': 'animation', 'stage_id': 'wait:1', 'verified': True}
        lobby = {'stage': 'challenge_lobby', 'verified': True, 'lives': 3, 'zero_streak': True, 'close_point': [1718, 60], 'point': [1, 1]}
        for account in ACCOUNTS:
            frames = [RESULT, RESULT, anim, run_end, run_end, run_end, lobby, lobby, {'stage': 'lobby', 'verified': True}]
            r = self.runner(frames, account, allow=False)
            r.run_end_seen = time.monotonic() - 5
            with patch.object(runtime.time, 'sleep'), patch.object(runtime, 'RUN_END_SETTLE_SECONDS', 0): r.run()
            sent = [c.args[0][0] for c in r.send.call_args_list]
            self.assertEqual(sent, ['close_result', 'close_run_end', 'leave_challenge'], account)
            self.assertEqual(r.session.data['matches'], [])


class StaleOwnership(unittest.TestCase):
    def service(self, account):
        flags = {}
        store = SimpleNamespace(flag=lambda a, n, v=None: flags.__setitem__((a, n), json.loads(json.dumps(v))) if v is not None else flags.get((a, n)),
                                unresolved=lambda a: [])
        w = SimpleNamespace(id=account, name=account, store=store, operation=None, stop=threading.Event(),
                            emergency=threading.Event(), control=threading.RLock(), paused=threading.Event(),
                            cfg={'data_dir': tempfile.gettempdir()}, resume=Mock(), pause=Mock(), start_remote=Mock())
        s = ChallengeService.__new__(ChallengeService)
        s.w = w; s.task = {'enabled': False, 'phase': 'superseded'}; s.thread = None; s.next_request = None
        s.abort = threading.Event(); s.save = Mock(); s.manager = None
        store.flag(account, 'manual_pause', 'challenge_owned')
        return w, s

    def test_new_request_runs_exit_then_request_instead_of_staying_paused(self):
        for account in ACCOUNTS:
            w, s = self.service(account); done = Mock()
            with patch.object(s, 'activate') as activate:
                self.assertTrue(s.defer('cid', 'arena', done))
            activate.assert_called_once_with(restoring=True)
            self.assertTrue(s.task['stop_requested']); self.assertEqual(s.next_request[1], 'arena')

    def test_manager_start_cleans_left_over_ownership(self):
        w, s = self.service('account3')
        with patch.object(s, 'activate') as activate:
            s.restore()
        activate.assert_called_once_with(restoring=True); self.assertEqual(s.next_request[1], 'resume')

    def test_leftover_challenge_screen_at_start_is_cleaned_even_without_ownership(self):
        w, s = self.service('account3'); w.store.flag('account3', 'manual_pause', False)
        s.task = {'enabled': False, 'phase': 'stopped'}
        with patch.object(s, 'leftover_screen', return_value=True), patch.object(s, 'activate') as activate:
            s.restore()
        activate.assert_called_once_with(restoring=True)
        w, s = self.service('account2'); w.store.flag('account2', 'manual_pause', False)
        with patch.object(s, 'leftover_screen', return_value=False), patch.object(s, 'activate') as activate:
            s.restore()
        activate.assert_not_called()

    def test_failed_exit_still_releases_and_runs_the_request(self):
        for account in ACCOUNTS:
            w, s = self.service(account); done = Mock()
            s.task = {'enabled': True}; s.next_request = ('cid', 'arena', done, False)
            runner = Mock(side_effect=RuntimeError('챌린지 미확인 화면: 입력 중단'))
            with patch('rta_challenge.runtime.Runner', runner), patch('rta_local.entry.LobbyEntry'):
                s.root_path = None
                with patch.object(s, 'connect_runner', side_effect=RuntimeError('x')):
                    s.w.cfg['_config_path'] = str(ROOT / 'manager-config.json')
                    s.run()
            self.assertFalse(w.store.flag(account, 'manual_pause'))
            w.start_remote.assert_called_once_with('cid', 'arena', done, channel_repeat=False)


class ChallengeLobbyToArena(unittest.TestCase):
    def setUp(self):
        self.f = safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def test_follow_up_arena_from_challenge_screens_uses_activity_switch(self):
        for account in ACCOUNTS:
            w = self.f.worker(account)[0]
            w.world_cycle = SimpleNamespace(active=False, task={}, stop_validation=Mock())
            w.state = 'challenge_lobby'
            with patch.object(w.activity, 'request') as request, patch.object(w.arena_cycle, 'start_request') as direct:
                w.start_remote('cid', 'arena', Mock())
            self.assertEqual(request.call_args.args[1], 'arena'); direct.assert_not_called()


class WorldBossSettlingNotice(unittest.TestCase):
    def test_notice_is_recognized_and_closed_keeping_runs(self):
        raw = Image.open(ROOT / 'qa-native/world-boss-20261117/wb-settling-notice-20261119.png').convert('RGB')
        v = WorldBossVision(ROOT / 'profiles', {}); v.enabled = True
        facts = v.facts(raw, raw.resize((1000, 562)))
        self.assertEqual(facts['state'], 'wb_unavailable'); self.assertEqual(facts['close_xy'], [500, 339])
        f = safety.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
        for account in ACCOUNTS:
            w = f.worker(account)[0]; c = w.world_boss
            c.task = {'enabled': True, 'id': 'auto', 'day': day(), 'phase': 'entry', 'played': 0}
            w.streak = 2
            with patch.object(c, 'execute', return_value=True) as execute:
                c.tick(Observation('wb_unavailable', dict(facts), {}), 100)
            self.assertTrue(c.task['unavailable']); self.assertEqual(c.task['phase'], 'return')
            self.assertEqual(execute.call_args.args[1], 'world_boss_close_notice')


if __name__ == '__main__':
    unittest.main()
