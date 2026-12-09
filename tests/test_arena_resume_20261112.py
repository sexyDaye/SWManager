"""User 2026-11-12: the Arena button leaves the running dungeon, spends the
wings, then continues that same dungeon. With no dungeon running it does Arena
only and comes back to the village for normal automatic management."""
import unittest
from unittest.mock import patch
from swmanager.vision import Observation
import test_safety as fixture


class ArenaResume(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.results = []

    def request(self, o):
        self.f.rec.observation = o
        with patch.object(self.w.rec, 'recognize', return_value=o):
            self.a.start_request('c1', lambda *args: self.results.append(args))

    def finish(self, o):
        self.a.request['returning'] = True; self.a.set_phase('')
        self.w.store.flag(self.w.id, 'arena_return_dragon', True)
        self.w.remote_ticket = None
        for _ in range(3):
            self.w.streak = 2; self.a.return_dragon(10); self.a.tick(o, 10)
            if self.results: break

    def test_running_death_dungeon_is_continued(self):
        self.w.store.flag(self.w.id, 'dungeon', 'death')
        self.request(Observation('running', {'dungeon': 'death', 'difficulty': 'hard'}, {}))
        self.assertEqual(self.a.request['resume'], 'death')
        self.finish(Observation('running', {'dungeon': 'death', 'difficulty': 'hard'}, {}))
        self.assertIsNone(self.w.remote_ticket)                       # no switch to Dragon
        self.assertEqual(self.results[0][1], 'succeeded')
        self.assertIn('이어서 진행', self.results[0][2])

    def test_folded_repeat_battle_on_village_counts_as_running(self):
        self.w.store.flag(self.w.id, 'dungeon', 'giant')
        self.request(Observation('dungeon_home', {'menu': 'repeat', 'battle_button': [1, 2]}, {}))
        self.assertEqual(self.a.request['resume'], 'giant')

    def test_no_dungeon_returns_to_village_and_finishes(self):
        self.w.store.flag(self.w.id, 'dungeon', 'dragon')
        self.request(Observation('dungeon_home', {'menu': 'repeat'}, {}))
        self.assertIsNone(self.a.request['resume'])
        self.finish(Observation('dungeon_home', {'menu': 'repeat'}, {}))
        self.assertIsNone(self.w.remote_ticket)
        self.assertEqual(self.results[0][1], 'succeeded')
        self.assertIn('메인 화면', self.results[0][2])


if __name__ == '__main__':
    unittest.main()


class ArenaDuringInferas(unittest.TestCase):
    """User 2026-11-13: the Arena button was refused during an Inferas batch."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle; self.d = self.w.dimension_cycle
        self.d.task = {'enabled': True, 'phase': 'running', 'inflight': True, 'automatic': True,
                       'regions': ['inferath'], 'index': 0, 'completed': {}, 'peek_at': 1e18}
        self.results = []

    def test_request_is_accepted_window_folded_and_inferas_resumed(self):
        running = Observation('dimension_running', {'region': 'inferath', 'stage': 5, 'count': 16}, {})
        self.f.rec.observation = running
        with patch.object(self.w.rec, 'recognize', return_value=running):
            self.w.start_remote('c1', 'arena', lambda *args: self.results.append(args))
        self.assertEqual(self.a.request['resume'], 'dimension')
        self.assertEqual(self.d.decide(running)[0], 'dimension_peek_home')   # fold now, not in 10 min
        home = Observation('dungeon_home', {'menu': 'repeat', 'arena_layout': 'arena_home_repeat', 'wings': 4,
                                            'battle_button': [1, 2]}, {})
        self.assertFalse(self.d.tick(home, 0))                                # village belongs to the Arena
        self.a.request['returning'] = True; self.a.set_phase('')
        self.w.streak = 2; self.a.tick(home, 10)
        self.assertEqual(self.results[-1][1], 'succeeded')
        self.assertIn('인페라스 이어서 진행', self.results[-1][2])
        self.assertIsNone(self.a.request)
        self.assertEqual(self.d.decide(home)[0], 'dimension_open_repeat')    # Inferas window reopened

    def test_live_village_frame_without_dungeon_finishes(self):
        self.d.task = {}
        home = Observation('dungeon_home', {'menu': 'repeat', 'arena_layout': 'arena_home_repeat'}, {})
        self.f.rec.observation = home
        with patch.object(self.w.rec, 'recognize', return_value=home):
            self.a.start_request('c2', lambda *args: self.results.append(args))
        self.a.request['returning'] = True; self.a.set_phase('')
        self.w.streak = 2; self.a.tick(home, 10)
        self.assertIn('메인 화면', self.results[-1][2])


class RequestsDuringEnergyHold(unittest.TestCase):
    """2026-11-13 16:31/16:45 accounts 1·2: requests during the energy hold
    (no crystals to recharge) waited for a dungeon restart that cannot come,
    timed out and paused management."""
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle; self.results = []
        self.a.energy_hold = {'reason': 'insufficient_crystals', 'since': 1, 'settled': 1}

    def test_arena_request_finishes_while_energy_is_held(self):
        self.w.store.flag(self.w.id, 'dungeon', 'dragon')
        o = Observation('dungeon_home', {'menu': 'basic', 'energy': 13}, {})
        self.f.rec.observation = o
        with patch.object(self.w.rec, 'recognize', return_value=o):
            self.a.start_request('c1', lambda *args: self.results.append(args))
        self.a.request['returning'] = True; self.a.set_phase('')
        self.w.store.flag(self.w.id, 'arena_return_dragon', True); self.w.remote_ticket = None
        self.w.streak = 2; self.a.tick(o, 10)
        self.assertEqual(self.results[0][1], 'succeeded')
        self.assertIn('에너지 50', self.results[0][2])
        self.assertFalse(self.w.store.flag(self.w.id, 'arena_return_dragon'))
        self.assertFalse(self.w.paused.is_set())

    def test_dungeon_request_is_answered_not_timed_out(self):
        self.w.remote_ticket = {'id': 'r1', 'action': 'dungeon:dragon', 'phase': 'requested', 'expires': 1e12,
                                'callback': lambda *args: self.results.append(args)}
        self.w.store.flag(self.w.id, 'dungeon_change_pending', 'dragon')
        o = Observation('dungeon_home', {'menu': 'basic', 'energy': 9}, {})
        self.w.streak = 2; self.a.tick(o, 10)
        self.assertIsNone(self.w.remote_ticket)
        self.assertEqual(self.results[0][1], 'cancelled')
        self.assertIn('에너지 50', self.results[0][2])
        self.assertFalse(self.w.store.flag(self.w.id, 'dungeon_change_pending'))
