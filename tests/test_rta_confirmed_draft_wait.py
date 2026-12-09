"""Verified own draft confirmation may wait for the opponent's timer.

RTA_RUNTIME_UNDER_TEST optionally selects a staged runtime; default is the
installed project module. Every capture/tap is an in-memory test double.
"""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import Mock

from swmanager.world_arena import Controller

if os.environ.get('RTA_RUNTIME_UNDER_TEST'):
    spec = importlib.util.spec_from_file_location(
        'swmanager._confirmed_draft_wait_runtime', Path(os.environ['RTA_RUNTIME_UNDER_TEST']))
    runtime = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime)
    LocalRunner, GuardedDispatcher = runtime.LocalRunner, runtime.GuardedDispatcher
else:
    from swmanager.world_arena_runtime import LocalRunner, GuardedDispatcher


class ConfirmedDraftWaitTests(unittest.TestCase):
    def setUp(self):
        self.controller = Controller('account1', list('abcdefghij'))
        self.controller.budget.reserve('match', 30)
        self.clock = 1.0
        self.fresh = None
        self.tap = Mock(return_value=True)
        self.reports = []
        dispatch = GuardedDispatcher(
            lambda: self.fresh, self.tap, lambda: self.clock, lambda: False)
        self.runner = LocalRunner(self.controller, dispatch, self.reports.append)

    def frame(self, now, stage='leader', **changes):
        return {**dict(account='account1', verified=True, captured_at=now,
                       match_id='match', stage=stage, stage_id=stage + '1',
                       own_turn=True, size=(1000, 562), remaining=list('abcd'),
                       leader_eligible=['b'], selected_leader='b',
                       opponent=list('fghij'), selected_ban='f', confirm_enabled=True,
                       controls={'leader': {'b': [100, 200]},
                                 'confirm_leader': [600, 30], 'confirm_ban': [600, 30]}),
                **changes}

    def step(self, frame, fresh=None):
        self.clock = frame['captured_at']
        self.fresh = frame if fresh is None else fresh
        return self.runner.step(frame, self.clock)

    def confirm_then_ack(self, stage):
        action = self.step(self.frame(1.0, stage))
        self.assertEqual(action.kind, 'confirm_' + stage)
        self.assertIsNone(self.step(self.frame(1.1, stage, confirm_enabled=False)))
        self.assertEqual(self.controller.data['acked'], [action.token])
        self.assertIsNone(self.runner.pending)
        self.assertIsNone(self.controller.data['pending_action'])
        return action

    def test_confirmed_ban_wait_does_not_report_opponent_timer_as_no_action(self):
        self.confirm_then_ack('ban')
        for now in (2.9, 4.0, 15.0, 30.0):
            self.assertIsNone(self.step(self.frame(now, 'ban', confirm_enabled=False)))
        self.assertEqual(self.reports, [])
        self.assertFalse(self.runner.queue_blocked)
        self.tap.assert_called_once_with((600, 30))

    def test_confirmed_leader_wait_does_not_report_opponent_timer_as_no_action(self):
        self.confirm_then_ack('leader')
        for now in (2.9, 4.0, 15.0, 30.0):
            self.assertIsNone(self.step(self.frame(now, confirm_enabled=False)))
        self.assertEqual(self.reports, [])
        self.assertFalse(self.runner.queue_blocked)
        self.tap.assert_called_once_with((600, 30))

    def test_confirmed_wait_is_bounded_from_actual_ack(self):
        self.confirm_then_ack('leader')
        self.step(self.frame(36.0, confirm_enabled=False))
        self.assertEqual(self.reports, [])  # 34.9 seconds after ACK at 1.1.
        self.step(self.frame(36.2, confirm_enabled=False))
        self.assertEqual([e['reason'] for e in self.reports], ['no_usable_action'])
        self.assertTrue(self.runner.queue_blocked)
        self.tap.assert_called_once_with((600, 30))

    def test_wrong_selection_cannot_use_confirmation_wait_exemption(self):
        self.controller.data['acked'].append('match:leader1:leader')
        self.step(self.frame(1.0))
        self.step(self.frame(1.1, confirm_enabled=False))
        self.step(self.frame(4.0, selected_leader='c', confirm_enabled=False))
        self.assertEqual([e['reason'] for e in self.reports], ['no_usable_action'])
        self.assertTrue(self.runner.queue_blocked)
        self.tap.assert_called_once_with((600, 30))

    def test_reenabled_confirm_cannot_use_confirmation_wait_exemption(self):
        self.confirm_then_ack('leader')
        self.step(self.frame(4.0, confirm_enabled=True))
        self.assertEqual([e['reason'] for e in self.reports], ['no_usable_action'])
        self.tap.assert_called_once_with((600, 30))

    def test_unconfirmed_missing_action_still_reports(self):
        for now in (1.0, 3.1):
            self.step(self.frame(now, leader_eligible=[], leader_selectable=[]))
        self.assertEqual([e['reason'] for e in self.reports], ['no_usable_action'])
        self.assertTrue(self.runner.queue_blocked)
        self.tap.assert_not_called()

    def test_confirmation_from_previous_stage_cannot_hide_missing_new_action(self):
        self.confirm_then_ack('leader')
        for now in (3.0, 5.1):
            self.step(self.frame(now, stage_id='leader2', leader_eligible=[], leader_selectable=[]))
        self.assertEqual([e['reason'] for e in self.reports], ['no_usable_action'])
        self.assertTrue(self.runner.queue_blocked)
        self.tap.assert_called_once_with((600, 30))

    def test_pending_unacknowledged_confirmation_still_times_out(self):
        action = self.step(self.frame(1.0))
        self.step(self.frame(36.0))
        self.assertEqual([e['reason'] for e in self.reports], ['input_ack_timeout'])
        self.assertEqual(self.runner.pending[0], action)
        self.assertEqual(self.controller.data['acked'], [])
        self.tap.assert_called_once_with((600, 30))

    def test_confirmed_wait_does_not_suppress_later_unknown_screen(self):
        self.confirm_then_ack('leader')
        self.step(self.frame(7.2, 'draft_unknown', verified=False))
        self.assertEqual([e['reason'] for e in self.reports], ['screen_facts_unverified'])
        self.assertTrue(self.runner.queue_blocked)
        self.tap.assert_called_once_with((600, 30))

    def test_waiting_ban_proceeds_to_new_leader_without_extra_confirmation(self):
        self.confirm_then_ack('ban')
        self.step(self.frame(8.0, 'ban', confirm_enabled=False))
        action = self.step(self.frame(9.0, selected_leader=None))
        self.assertEqual((action.kind, action.value), ('leader', 'b'))
        self.assertEqual(self.tap.call_args_list, [unittest.mock.call((600, 30)),
                                                  unittest.mock.call((100, 200))])
        self.assertEqual(self.reports, [])
        self.assertFalse(self.runner.queue_blocked)

    def test_fault_latch_allows_current_match_but_never_another_queue(self):
        self.runner.persist_queue = Mock(return_value=True)
        self.runner.alert('guarded_input_blocked')
        self.assertTrue(self.runner.queue_blocked)
        self.assertEqual(self.step(self.frame(1.0, selected_leader=None)).kind, 'leader')
        self.step(self.frame(2.0, 'animation', own_turn=False))
        self.controller.budget.data['pending'] = None
        self.step(self.frame(3.0, 'lobby', wings=29, mode='ranking'))
        self.assertEqual(self.runner.metrics['inputs'], 1)
        self.runner.persist_queue.assert_not_called()
        self.tap.assert_called_once_with((100, 200))


if __name__ == '__main__':
    unittest.main()
