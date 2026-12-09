"""2026-12-04 08:41~08:50 옥절: the owner '탐색 8시간 시작' request waited 9 minutes because the
(Ameria) repeat window stayed open. The request now folds that window with the guarded Arena fold
(the background battle keeps running) so the village can open exploration (design 06).

No real input: the fixture's fake device only records taps.
"""
import unittest
from unittest.mock import patch

from swmanager.vision import Observation
import test_safety as fixture

RUNNING = {'energy': 75, 'battle_name': '죽던 · 심연 하드', 'battle_supported': True,
           'dungeon': 'death', 'difficulty': 'hard', 'ameria_remaining': 257}


class FoldForRequest(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        self.w.account['exploration'] = {'target': 'chaos5', 'recharge_enabled': False}
        self.c = self.w.exploration_cycle
        self.w.streak = 2; self.w.expected = None; self.w.remote_ticket = None
        self.w.arena_cycle.phase = ''

    def running(self, facts=None):
        return Observation('running', dict(RUNNING, **(facts or {})), {})

    def test_pending_request_folds_open_repeat_window(self):
        self.c.request('r1', lambda *a: None)
        with patch.object(self.w.arena_cycle, 'tap', return_value=True) as tap:
            self.assertEqual(self.c.request_tick(self.running(), 10.0), 'folded')
        tap.assert_called_once()
        self.assertEqual(tap.call_args.args[1:3], ('arena_peek', [934, 81]))
        self.assertFalse(self.c.active)                 # exploration opens only at the village
        self.assertEqual(self.c.pending_request()['opens'], 0)

    def test_no_request_never_folds(self):
        with patch.object(self.w.arena_cycle, 'tap', return_value=True) as tap:
            self.assertFalse(self.c.request_tick(self.running(), 10.0))
        tap.assert_not_called()

    def test_other_owner_or_unsupported_battle_never_folds(self):
        self.c.request('r1', lambda *a: None)
        with patch.object(self.w.arena_cycle, 'tap', return_value=True) as tap:
            self.w.arena_cycle.phase = 'drain'
            self.assertFalse(self.c.request_tick(self.running(), 10.0))
            self.w.arena_cycle.phase = ''
            self.w.remote_ticket = {'id': 'x', 'action': 'dungeon:death', 'phase': 'requested',
                                    'expires': 1e12, 'callback': lambda *a: None}
            self.assertFalse(self.c.request_tick(self.running(), 10.0))
            self.w.remote_ticket = None
            self.assertFalse(self.c.request_tick(self.running({'battle_supported': False}), 10.0))
            self.w.expected = {'dungeon_stop_confirm'}
            self.assertFalse(self.c.request_tick(self.running(), 10.0))
            self.w.expected = None
            # finished/sold results belong to the sale audit, not to this fold
            self.assertFalse(self.c.request_tick(Observation('finished', dict(RUNNING), {}), 10.0))
        tap.assert_not_called()

    def test_refused_tap_returns_false_and_village_still_opens(self):
        self.c.request('r1', lambda *a: None)
        with patch.object(self.w.arena_cycle, 'tap', return_value=False):
            self.assertFalse(self.c.request_tick(self.running(), 10.0))
        home = Observation('dungeon_home', {'menu': 'repeat', 'energy': 75}, {})
        self.assertTrue(self.c.request_tick(home))
        self.assertTrue(self.c.active)

    def test_tick_stops_the_frame_after_folding(self):
        self.c.request('r1', lambda *a: None)
        with patch.object(self.w.arena_cycle, 'tap', return_value=True):
            self.assertTrue(self.c.tick(self.running(), 10.0))


if __name__ == '__main__':
    unittest.main()
