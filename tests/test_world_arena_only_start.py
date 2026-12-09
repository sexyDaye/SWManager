"""The exclusive-account button must use the guarded worker start route."""
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swmanager.dashboard import Dashboard


class ExclusiveValidationStartTests(unittest.TestCase):
    def setUp(self):
        self.dashboard = Dashboard.__new__(Dashboard)
        self.dashboard.root = Mock()
        self.order = []
        self.cycle = SimpleNamespace(task={}, request_validation=Mock())
        self.cycle.request_start = Mock(side_effect=lambda daily: self.order.append(('request', daily)))
        self.worker = SimpleNamespace(account={'activity_mode': 'world_arena_only'}, name='1번 계정',
            world_cycle=self.cycle, history=[], control=nullcontext())
        self.dashboard.manager = SimpleNamespace(resume_worker=Mock(
            side_effect=lambda worker: self.order.append(('resume', worker))))
        self.dashboard.async_call = lambda function: function()
        self.dashboard.label = Mock(return_value=Mock())
        self.window = Mock()
        self.commands = {}
        def button(window, text, command, *args):
            self.commands[text] = command
            return Mock()
        self.dashboard.button = button

    def open_dialog(self):
        self.dashboard.open_panel=Mock(return_value=self.window)
        self.dashboard.close_panel=Mock()
        self.dashboard.activity_dialog(self.worker)

    def test_one_match_intent_resumes_before_request_and_leaves_fresh_lobby_check_to_worker(self):
        # Legacy API remains guarded; the user-facing menu now uses total30.
        self.dashboard.start_world_arena(self.worker,False)
        self.assertEqual(self.order, [('resume', self.worker), ('request', False)])
        self.cycle.request_validation.assert_not_called()

    def test_blocked_account_never_resumes_or_requests_match(self):
        self.cycle.task['automation_blocked'] = True
        with self.assertRaisesRegex(ValueError, '추가 매칭은 차단'):
            self.dashboard.start_world_arena(self.worker,False)
        self.dashboard.manager.resume_worker.assert_not_called()
        self.cycle.request_start.assert_not_called()
        self.cycle.request_validation.assert_not_called()


if __name__ == '__main__':
    unittest.main()
