"""2026-11-13 user: completed repeat/exploration icons on the left of the World
Arena lobby were never pressed. The 'SWC2026' banner moved the icon from
y~218 to y~299 (normalized); the search stopped at y 280. A finished request
also left the account idle in the lobby (11-12: 28 min)."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from PIL import Image
from swmanager.world_arena_live import WorldCycle

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / 'qa-native/lobby-badge-20261113'


class LobbyBadge(unittest.TestCase):
    def test_badge_below_the_swc_banner_is_found_and_battle_has_none(self):
        if not DIR.exists():
            self.skipTest('captured frames are required')
        cycle = WorldCycle.__new__(WorldCycle)
        scaled = lambda name: Image.open(DIR / name).convert('RGB').resize((1000, 562), Image.Resampling.LANCZOS)
        x, y, w, h = cycle.lobby_badge(scaled('account1-lobby-badge-swc.png'))
        self.assertLessEqual(abs((y + h / 2) - 299), 6)
        self.assertIsNone(cycle.lobby_badge(scaled('account2-battle-no-badge.png')))


class LeaveFinishedLobby(unittest.TestCase):
    def worker(self, **task):
        from swmanager.engine import Worker
        w = Worker.__new__(Worker)
        w.account = {}; w.remote_ticket = None; w.operation = None; w.id = 'account1'
        w.activity = SimpleNamespace(active=False)
        w.store = SimpleNamespace(unresolved=lambda account: [])
        w.last_image = object()
        w.world_cycle = SimpleNamespace(active=False, task=task, leave_for_activity=Mock(return_value=True))
        return w

    def test_finished_request_leaves_the_lobby(self):
        w = self.worker(no_more_matches=True, phase='request_complete')
        self.assertTrue(w.leave_finished_world_lobby({'stage': 'lobby'}, 10))
        w.world_cycle.leave_for_activity.assert_called_once()

    def test_running_or_requested_batch_and_observation_accounts_stay(self):
        for task in ({'no_more_matches': False}, {'no_more_matches': True, 'start_requested': {'batch': 30}}):
            w = self.worker(**task)
            self.assertFalse(w.leave_finished_world_lobby({'stage': 'lobby'}, 10))
        w = self.worker(no_more_matches=True); w.account = {'observation_only': True}
        self.assertFalse(w.leave_finished_world_lobby({'stage': 'lobby'}, 10))
        w.world_cycle.leave_for_activity.assert_not_called()


if __name__ == '__main__':
    unittest.main()


class ArenaAndTowerBadge(unittest.TestCase):
    """The same icon on Arena and Trial screens is pressed between battles."""
    def setUp(self):
        if not (ROOT / 'qa-native/arena-badge-20261113').exists():
            self.skipTest('captured frames are required')
        import test_safety as fixture
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle; self.w.cfg['arena_rivals_enabled'] = True

    def test_arena_presses_the_icon_then_settles_and_probes_again(self):
        from swmanager.vision import Observation
        w = self.w
        w.last_image = Image.open(ROOT / 'qa-native/arena-badge-20261113/arena-lobby-badge.png').convert('RGB')
        self.a.set_phase('drain'); self.a.request = {'id': 'r', 'callback': lambda *a: None, 'expires': 1e9}
        o = Observation('arena_lobby', {'arena_action': 'arena_rivals', 'arena_xy': [860, 354], 'wings': 3}, {})
        w.streak = 2; w.rec.observation = o
        self.assertTrue(self.a.tick(o, 100))
        self.assertEqual(w.last_action, 'arena_open_completed_dungeon')
        finished = Observation('finished', {'energy': '300', 'dungeon': 'dragon'}, {})
        w.streak = 2
        self.assertFalse(self.a.tick(finished, 110))          # the sale/restart path takes over
        self.assertEqual(self.a.phase, '')
        self.assertIsNotNone(self.a.request)                   # the explicit request survives
        self.assertTrue(w.store.flag(w.id, 'arena_probe_after_service'))

    def test_the_list_modal_is_closed_before_pressing_the_icon(self):
        from swmanager.vision import Observation
        w = self.w
        w.last_image = Image.open(ROOT / 'qa-native/arena-badge-20261113/arena-lobby-badge.png').convert('RGB')
        self.a.set_phase('drain')
        o = Observation('arena_match', {'refresh_xy': [771, 135], 'wings': 1, 'match_rows': []}, {})
        w.streak = 2; w.rec.observation = o
        self.assertTrue(self.a.tick(o, 100))
        self.assertEqual(w.last_action, 'arena_close_rivals')

    def test_energy_result_opened_by_the_icon_is_handed_to_the_sale(self):
        from swmanager.vision import Observation
        w = self.w; self.a.set_phase('drain'); self.a.badge_tap_at = 95
        result = Observation('finished', {'arena_layout': 'dungeon_energy_result', 'arena_action': 'close_energy_result',
                                          'arena_xy': [934, 80], 'energy': '11', 'energy_shortage': 'true'}, {})
        w.streak = 2
        self.assertFalse(self.a.tick(result, 100))             # the sale owns the result; drain resumes later
        charge = Observation('charge_method', {'charge_close_xy': [743, 157]}, {})
        self.assertFalse(self.a.tick(charge, 101))           # the balance check owns it

    def test_closed_energy_result_back_in_the_arena_keeps_draining(self):
        from swmanager.vision import Observation
        w = self.w; self.a.set_phase('drain')
        self.a.energy_return = True; w.store.flag(w.id, 'energy_notice_return', True)
        lobby = Observation('arena_lobby', {'arena_action': 'arena_rivals', 'arena_xy': [860, 354], 'wings': 2}, {})
        w.streak = 2; w.rec.observation = lobby; w.last_image = None
        self.a.tick(lobby, 100)
        self.assertFalse(self.a.energy_return)
        self.assertNotEqual(w.last_action, None)

    def test_tower_screen_reports_the_icon(self):
        from swmanager.vision import Recognizer
        r = Recognizer(ROOT / 'profiles/account1.json')
        o = r.recognize(Image.open(ROOT / 'qa-native/arena-badge-20261113/tower-summary-badge.png').convert('RGB'))
        self.assertTrue(o.state.startswith('tower_'))
        self.assertIsNotNone(o.facts.get('repeat_complete_xy'))


class BackgroundInferasResult(unittest.TestCase):
    """2026-11-13 12:00 accounts 1/3: the background Inferas batch ended (red
    energy short). The automatic dungeon return opened its result and waited."""
    def test_result_is_settled_even_with_the_automatic_dungeon_ticket(self):
        import test_safety as fixture
        from swmanager.vision import Observation
        f = fixture.SafetyTests(); f.setUp(); self.addCleanup(f.doCleanups)
        w = f.w; d = w.dimension_cycle
        d.task = {'enabled': False, 'phase': 'background_for_world_arena', 'automatic': True,
                  'regions': ['inferath'], 'index': 0}
        w.remote_ticket = {'id': 'initial-account1', 'action': 'dungeon:dragon', 'initial': True,
                           'callback': lambda *a: None, 'phase': 'requested', 'expires': 1e12}
        o = Observation('dimension_finished', {'region': 'inferath', 'stage': 5, 'complete_verified': False,
                                               'energy_shortage_verified': True, 'count': 22}, {})
        d.tick(o, 0)
        self.assertIsNone(w.remote_ticket)
        self.assertTrue(d.active and d.exiting)
        w.remote_ticket = {'id': 'user', 'action': 'dungeon:giant', 'callback': lambda *a: None,
                           'phase': 'requested', 'expires': 1e12}
        d.task = {'enabled': False, 'phase': 'background_for_world_arena', 'automatic': True,
                  'regions': ['inferath'], 'index': 0}
        self.assertFalse(d.tick(o, 0))                       # a user's dungeon change is not overridden here
        self.assertEqual(w.remote_ticket['id'], 'user')


class FinishedLobbyReasons(unittest.TestCase):
    """2026-11-22 14:04 account3: finished lobby never left, no reason logged; a dungeon/
    Ameria request in the lobby and the lobby-leave waited on each other."""
    def worker(self, ticket=None, leave=True):
        from swmanager.engine import Worker
        w = Worker.__new__(Worker)
        w.account = {}; w.remote_ticket = ticket; w.operation = None; w.id = 'account3'
        w.activity = SimpleNamespace(active=False)
        w.store = SimpleNamespace(unresolved=lambda account: [])
        w.last_image = object()
        w.world_cycle = SimpleNamespace(active=False, task={'no_more_matches': True, 'phase': 'request_complete'},
                                        leave_for_activity=Mock(return_value=leave), leave_block='runtime_pending')
        return w

    def test_dungeon_request_does_not_keep_the_account_in_the_lobby(self):
        w = self.worker({'action': 'dungeon:dragon', 'phase': 'requested', 'expires': 1e9})
        self.assertTrue(w.leave_finished_world_lobby({'stage': 'lobby'}, 10))
        w.world_cycle.leave_for_activity.assert_called_once()

    def test_refusal_reason_is_logged(self):
        w = self.worker(leave=False)
        with self.assertLogs('swmanager', 'INFO') as logs:
            self.assertFalse(w.leave_finished_world_lobby({'stage': 'lobby'}, 100))
        self.assertTrue(any('not left yet: leave:runtime_pending' in line for line in logs.output))
        w = self.worker({'action': 'purchase', 'phase': 'requested'})
        with self.assertLogs('swmanager', 'INFO') as logs:
            self.assertFalse(w.leave_finished_world_lobby({'stage': 'lobby'}, 100))
        self.assertTrue(any('remote_ticket:purchase' in line for line in logs.output))
