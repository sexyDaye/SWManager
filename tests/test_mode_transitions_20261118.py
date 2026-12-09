"""2026-11-18 mode transition checks (all accounts).

A ranked World Arena -> Dimension Arena folds World Arena after its match.
B a World Arena start waits for a running bounded activity instead of
  taking over the tick (then halting/pausing after 90 s).
C a challenge follow-up that is refused after the match still answers.
D a blessing start (crystals off) is refused before a challenge is stopped.
E challenge -> ranked World Arena: Resume is deferred to the match end.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_safety as safety
from swmanager.control import resume_worker

ACCOUNTS = ('account1', 'account2', 'account3')


class Base(unittest.TestCase):
    def setUp(self):
        self.f = safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def workers(self):
        return [self.f.worker(a)[0] for a in ACCOUNTS]


class WorldToDimensionArena(Base):
    def test_dimension_arena_request_folds_running_world_arena(self):
        for w in self.workers():
            w.world_cycle = SimpleNamespace(active=True, task={}, stop_validation=Mock())
            with patch.object(w.activity, 'request') as request, patch.object(w.dimension_arena, 'request') as direct:
                w.start_remote('cid-' + w.id, 'dimension_arena', Mock())
            w.world_cycle.stop_validation.assert_called_once()
            self.assertEqual(request.call_args.args[1], 'dimension_arena', w.id)
            direct.assert_not_called()

    def test_without_world_arena_dimension_arena_starts_directly(self):
        for w in self.workers():
            with patch.object(w.dimension_arena, 'request') as direct:
                w.start_remote('cid-' + w.id, 'dimension_arena', Mock())
            direct.assert_called_once()


class WorldStartWaits(Base):
    def test_each_running_activity_holds_the_world_arena_entry(self):
        for w in self.workers():
            self.assertIsNone(w.world_start_wait_reason())
            w.dimension_arena.task = {'enabled': True}
            self.assertIn('차원아레나', w.world_start_wait_reason()); w.dimension_arena.task = {}
            for phase in ('probe', 'drain'):
                w.arena_cycle.phase = phase
                self.assertIn('아레나', w.world_start_wait_reason())
            w.arena_cycle.phase = 'return'          # going back to the dungeon never blocks
            self.assertIsNone(w.world_start_wait_reason()); w.arena_cycle.phase = ''
            w.world_boss.task = {'enabled': True}
            self.assertIn('월드보스', w.world_start_wait_reason()); w.world_boss.task = {}
            w.exploration_cycle.task = {'enabled': True}
            self.assertIn('탐색', w.world_start_wait_reason()); w.exploration_cycle.task = {}
            w.tower_cycle.task = {'enabled': True}
            self.assertIn('시험의탑', w.world_start_wait_reason())
            self.assertTrue(w.tower_cycle.task['stop_requested'])
            w.tower_cycle.task = {'enabled': True, 'suspended_by': 'arena'}
            self.assertIsNone(w.world_start_wait_reason())

    def test_world_arena_request_stops_a_normal_arena_drain_outside_battle(self):
        # 2026-11-27 20:16 user: 옥절 should play World Arena, not spend normal Arena wings first.
        for w in self.workers():
            a = w.arena_cycle
            a.phase = 'drain'; a.pending_start = False; a.request = None
            self.assertIn('월드아레나', w.world_start_wait_reason())
            self.assertEqual(a.phase, 'return')
            w.state = 'arena_match'                 # still inside Arena: the return phase closes it first
            self.assertIn('닫고', w.world_start_wait_reason())
            w.state = 'arena_home_basic'            # home: World Arena entry proceeds
            self.assertIsNone(w.world_start_wait_reason())
            self.assertEqual(a.phase, '')            # 11-28: the stopped drain ends (no stale 'return' timeout later)
            a.phase = 'drain'; a.pending_start = True    # a battle we started finishes first
            self.assertIn('끝나면', w.world_start_wait_reason()); self.assertEqual(a.phase, 'drain')
            a.pending_start = False; a.request = {'id': 'x'}   # an explicit Arena request is kept
            self.assertIn('끝나면', w.world_start_wait_reason()); self.assertEqual(a.phase, 'drain')
            a.request = None; a.phase = ''; w.state = 'waiting'


class ChallengeFollowUp(unittest.TestCase):
    def service(self, account):
        from swmanager.challenge import ChallengeService
        import tempfile
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        flags = {}
        store = SimpleNamespace(flag=lambda a, n, v=None: flags.__setitem__((a, n), v) if v is not None else flags.get((a, n)),
                                unresolved=lambda a: [])
        w = SimpleNamespace(id=account, name=account, cfg={'data_dir': tmp.name, '_config_path': tmp.name + '/m.json'},
                            store=store, stop=threading.Event(), emergency=threading.Event(), control=threading.RLock(),
                            resume=Mock(), pause=Mock(), start_remote=Mock(side_effect=ValueError('크리스탈 사용 안 함 설정')))
        s = ChallengeService(w); s.task = {'enabled': True}; store.flag(account, 'manual_pause', 'challenge_owned')
        return w, s

    def test_refused_follow_up_answers_instead_of_killing_the_thread(self):
        for account in ACCOUNTS:
            w, s = self.service(account); done = Mock()
            s.next_request = ('cid', 'dungeon:giant', done, False)
            runner = Mock(); runner.return_value.run.return_value = None
            with patch('rta_challenge.runtime.Runner', runner), patch('rta_local.entry.LobbyEntry'):
                s.run()
            w.start_remote.assert_called_once()
            self.assertEqual(done.call_args.args[:2], ('cid', 'failed'))
            self.assertIn('크리스탈 사용 안 함', done.call_args.args[2])
            w.resume.assert_called_once()


class BlessingRefusedFirst(Base):
    def test_blessing_start_never_stops_a_running_challenge(self):
        for w in self.workers():
            w.challenge.defer = Mock(return_value=True)
            for target in ('dragon', 'giant', 'death'):
                with self.assertRaisesRegex(ValueError, '크리스탈 사용 안 함'):
                    w.start_remote('cid', 'blessing:' + target, Mock())
            w.challenge.defer.assert_not_called()
            # Turning the mode off is still accepted through the normal route.
            w.start_remote('cid', 'blessing:off', Mock())
            w.challenge.defer.assert_called_once()


class WorldArenaToChallenge(unittest.TestCase):
    """F: ranked World Arena running -> challenge request."""
    def worker(self, account, world):
        import json, tempfile
        from pathlib import Path
        from PIL import Image
        from swmanager.challenge import ChallengeService
        root = Path(__file__).resolve().parents[1]
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        flags = {}
        store = SimpleNamespace(flag=lambda a, n, v=None: flags.__setitem__((a, n), json.loads(json.dumps(v))) if v is not None else flags.get((a, n)),
                                unresolved=lambda a: [])
        w = SimpleNamespace(id=account, name=account, operation=None, store=store, world_cycle=world,
                            cfg={'data_dir': tmp.name, '_config_path': str(root / 'manager-config.json'), 'input_backend': 'mumu_direct'},
                            stop=threading.Event(), emergency=threading.Event(), control=threading.RLock(),
                            device=SimpleNamespace(observe=lambda: Image.open(root / 'qa-native/challenge-20261118/lobby.png')),
                            start_remote=Mock(), pause=Mock(), resume=Mock())
        w.challenge = ChallengeService(w)
        return w

    def world(self, in_flight):
        world = SimpleNamespace(active=True, task={'batch_request': {'id': 'b'}})
        def stop():
            world.task['no_more_matches'] = True
            if not in_flight: world.active = False
        world.stop_validation = Mock(side_effect=stop)
        return world

    def test_match_in_flight_finishes_then_enters_challenge(self):
        for account in ACCOUNTS:
            world = self.world(True); w = self.worker(account, world)
            with patch.object(w.challenge, 'activate') as activate:
                w.challenge.request('cid', Mock())
            world.stop_validation.assert_called_once(); activate.assert_not_called()
            self.assertEqual(w.start_remote.call_args.args[1], 'challenge_entry')

    def test_idle_ranked_lobby_switches_to_challenge_at_once(self):
        for account in ACCOUNTS:
            world = self.world(False); w = self.worker(account, world)
            with patch.object(w.challenge, 'activate') as activate:
                w.challenge.request('cid', Mock())
            world.stop_validation.assert_called_once(); activate.assert_called_once()
            w.start_remote.assert_not_called()


class TeamBattleNotice(unittest.TestCase):
    """G: 'WORLD ARENA 2vs2 TEAM BATTLE!' notice over the lobby is closed by its X."""
    def test_notice_is_closed_for_every_account_profile(self):
        from pathlib import Path
        from PIL import Image
        from rta_local.entry import LobbyEntry
        from swmanager.vision import Recognizer
        root = Path(__file__).resolve().parents[1]
        notice = Image.open(root / 'qa-native/challenge-20261118/stops-20261118/account3-team-battle-notice.jpg').convert('RGB')
        lobby_after_challenge = Image.open(root / 'qa-native/challenge-20261118/lobby.png').convert('RGB')
        for n in ('1', '2', '3'):
            w = SimpleNamespace(id='account' + n, cfg={'_config_path': str(root / 'rta-config.json'), 'input_backend': 'mumu_direct'},
                                rec=Recognizer(root / f'profiles/account{n}.json'), operation=None, history=[], device=Mock(), pause=Mock())
            entry = LobbyEntry(w)
            route = entry.describe(notice)
            self.assertEqual(route['action'], 'rta_close_team_battle_notice', n)
            self.assertEqual(route['xy'], [893, 37])
            for size in ((1280, 720), (960, 540)):
                self.assertEqual(entry.describe(notice.resize(size))['action'], 'rta_close_team_battle_notice')
            other = entry.describe(lobby_after_challenge)
            self.assertNotEqual((other or {}).get('action'), 'rta_close_team_battle_notice')


class ChallengeToWorldArena(Base):
    def test_resume_for_world_arena_is_deferred_to_match_end(self):
        for w in self.workers():
            w.challenge.defer = Mock(return_value=True); w.resume = Mock()
            manager = SimpleNamespace(workers=[w], control_lock=threading.RLock(), emergency=threading.Event(), cfg={})
            resume_worker(manager, w)
            w.challenge.defer.assert_called_once_with(None, 'resume', None)
            w.resume.assert_not_called()


if __name__ == '__main__':
    unittest.main()
