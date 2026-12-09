"""2026-11-23 account3: an unread result kept the match pending forever (later matches on
top, restored after restarts). A stable idle lobby with fewer wings retires it."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_rta_result_entry as base
from swmanager.world_arena import Controller, MatchJournal
from swmanager.world_arena_live import WorldCycle
from swmanager.world_arena_runtime import LocalRunner


class UnreadResult(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        c = WorldCycle.__new__(WorldCycle)
        c.w = SimpleNamespace(id='account3', cfg={'input_backend': 'mumu_direct'}, pause=Mock())
        c.task = {'no_more_matches': False}
        c.runtime = LocalRunner(Controller('account3', list('abcdefghij'), planner=object()), Mock(return_value=True), Mock(), Mock(return_value=True))
        c.save = Mock()
        self.c = c; self.ctrl = c.runtime.controller
        self.ctrl.budget.reserve('m1', 4)

    def lobby(self, wings):
        return {'account': 'account3', 'stage': 'lobby', 'verified': True, 'wings': wings, 'match_id': 'q'}

    def test_stable_lobby_with_spent_wing_retires_the_match(self):
        with patch('swmanager.world_arena_live.time.monotonic', side_effect=[100.0, 110.0]):
            self.assertFalse(self.c.retire_unread_result(self.lobby(3)))
            self.assertTrue(self.c.retire_unread_result(self.lobby(3)))
        self.assertIsNone(self.ctrl.budget.data['pending'])
        self.assertEqual(self.c.task['abandoned_matches'][-1]['reason'], 'result_not_read')

    def test_same_wings_or_passing_frame_keeps_it(self):
        self.assertFalse(self.c.retire_unread_result(self.lobby(4)))          # not started yet
        with patch('swmanager.world_arena_live.time.monotonic', side_effect=[100.0, 103.0]):
            self.assertFalse(self.c.retire_unread_result(self.lobby(3)))
            self.assertFalse(self.c.retire_unread_result(self.lobby(3)))      # < 8 s
        self.assertIsNotNone(self.ctrl.budget.data['pending'])

    def test_read_result_is_left_to_the_normal_settlement(self):
        self.ctrl.data['deferred_result'] = {'match_id': 'm1', 'result': 'draw'}
        with patch('swmanager.world_arena_live.time.monotonic', side_effect=[100.0, 110.0]):
            self.c.retire_unread_result(self.lobby(3))
            self.assertFalse(self.c.retire_unread_result(self.lobby(3)))


if __name__ == '__main__':
    unittest.main()
