"""Offline regressions for observed draft transitions and changing ally arrows.

Run against the project on PYTHONPATH. All captures and taps are in-memory;
Controller, LocalRunner and GuardedDispatcher are the production APIs.
"""
import unittest
from unittest.mock import Mock

from swmanager.world_arena import Action, Controller
from swmanager.world_arena_runtime import GuardedDispatcher, LocalRunner


class RtaTransitionRegressions(unittest.TestCase):
    def setUp(self):
        self.clock = 1.0
        self.controller = Controller('account1', list('abcdefghij'))
        self.controller.budget.reserve('match', 30)
        self.tap = Mock(return_value=True)
        self.reports = []
        self.fresh = None
        self.dispatch = GuardedDispatcher(
            lambda: self.fresh, self.tap, lambda: self.clock, lambda: False)
        self.runner = LocalRunner(self.controller, self.dispatch, self.reports.append)

    def frame(self, now, stage='leader', **facts):
        return {**dict(account='account1', verified=True, captured_at=now,
                       match_id='match', stage=stage, stage_id=stage + '1',
                       own_turn=True, size=(1000, 562)), **facts}

    def leader(self, now, **overrides):
        facts = dict(remaining=list('abcd'), leader_eligible=['b'],
                     selected_leader='b', confirm_enabled=True,
                     controls={'leader': {'b': [100, 200]},
                               'confirm_leader': [600, 30]})
        facts.update(overrides)
        return self.frame(now, **facts)

    def step(self, planned, fresh=None):
        self.clock = planned['captured_at']
        self.fresh = planned if fresh is None else fresh
        return self.runner.step(planned, self.clock)

    def age_existing_stage(self, frame):
        # The previous useful observation was three seconds earlier. A new
        # rejected action must get its own grace period, not inherit that age.
        self.runner.stage = self.runner.key(frame)
        self.runner.started = self.runner.last_progress = 1.0

    def assert_no_input_or_ack(self):
        self.tap.assert_not_called()
        self.assertEqual(self.controller.data['acked'], [])
        self.assertIsNone(self.controller.data['pending_action'])
        self.assertIsNone(self.runner.pending)
        self.assertEqual(self.runner.metrics['inputs'], 0)

    def test_leader_to_verified_animation_is_replan_without_input_or_ack(self):
        planned = self.leader(4.0, selected_leader=None)
        self.age_existing_stage(planned)
        fresh = self.frame(4.0, 'animation', own_turn=False)
        self.assertIsNone(self.step(planned, fresh))
        self.assertTrue(self.dispatch.phase_transition)
        self.assert_no_input_or_ack()
        self.assertFalse(self.runner.queue_blocked)
        self.assertEqual(self.reports, [])
        # A positively observed opponent/animation interval is ordinary wait.
        self.step(self.frame(7.0, 'animation', own_turn=False))
        self.assertEqual(self.reports, [])

    def test_phase_transition_requires_verified_fresh_same_match_and_account(self):
        planned = self.leader(4.0, selected_leader=None)
        invalid = (
            {'verified': False}, {'match_id': 'other'}, {'account': 'account2'},
            {'captured_at': 3.0}, {'paused': True}, {'unresolved_transaction': True},
        )
        for changes in invalid:
            with self.subTest(changes=changes):
                self.clock = 4.0
                self.fresh = {**self.frame(4.0, 'animation', own_turn=False), **changes}
                self.assertFalse(self.dispatch(Action('leader', 'b', 'leader'), planned))
                self.assertFalse(self.dispatch.phase_transition)
        self.tap.assert_not_called()

    def test_other_forward_phases_and_new_turn_are_non_dispatch_transitions(self):
        for before, after, kind in (
            ('pick', 'opponent_pick', 'pick'),
            ('ban', 'leader', 'ban'),
            ('turn', 'animation', 'target'),
            ('turn', 'turn', 'target'),
        ):
            with self.subTest(before=before, after=after):
                self.clock = 4.0
                planned = self.frame(4.0, before, actor_id='nicki', selected_skill=2)
                self.fresh = self.frame(4.0, after, actor_id='other', selected_skill=1)
                if before == after:
                    self.fresh['stage_id'] = 'next-turn'
                self.assertFalse(self.dispatch(Action(kind, 'ally:3', 'transition'), planned))
                self.assertTrue(self.dispatch.phase_transition)
        self.tap.assert_not_called()

    def test_ban_and_leader_disabled_confirmation_ack_only_original_choice(self):
        for stage, field, choice, other in (
            ('ban', 'selected_ban', 'f', 'g'),
            ('leader', 'selected_leader', 'b', 'c'),
        ):
            with self.subTest(stage=stage):
                action = Action('confirm_' + stage, None, 'confirmed-' + stage)
                frame = self.frame(1.0, stage, **{field: choice, 'confirm_enabled': False})
                old_key = LocalRunner.key(frame)
                self.assertTrue(LocalRunner.accepted(action, frame, old_key, draft_choice=choice))
                for changes in ({field: other}, {field: None}, {'verified': False},
                                {'match_id': 'other'}, {'confirm_enabled': True}):
                    self.assertFalse(LocalRunner.accepted(
                        action, {**frame, **changes}, old_key, draft_choice=choice))
                self.assertFalse(LocalRunner.accepted(action, frame, old_key, draft_choice=None))

    def test_wrong_leader_choice_does_not_clear_pending_confirmation(self):
        action = self.step(self.leader(1.0))
        self.assertEqual(action.kind, 'confirm_leader')
        self.assertEqual(self.runner.pending_draft_choice, 'b')
        self.assertIsNone(self.step(self.leader(1.1, selected_leader='c', confirm_enabled=False)))
        self.assertEqual(self.runner.pending[0], action)
        self.assertEqual(self.controller.data['acked'], [])
        self.assertIsNone(self.step(self.leader(1.2, confirm_enabled=False)))
        self.assertIsNone(self.runner.pending)
        self.assertEqual(self.controller.data['acked'], [action.token])
        self.tap.assert_called_once_with((600, 30))

    def target(self, now, label='ally:3', point=(240, 300), **overrides):
        facts = dict(actor_id='nicki', selected_skill=2,
                     combat_state_verified=True, controls={'target': {label: point}})
        facts.update(overrides)
        return self.frame(now, 'turn', **facts)

    def plan_target(self, *labels):
        # Emit through Controller so pending persistence and acknowledge checks
        # remain real. Only policy choice is fixed for this recognition replay.
        choices = iter(labels)
        self.controller.plan = Mock(side_effect=lambda frame, now: self.controller.emit(
            'target', next(choices), 'match:turn1:target'))

    def test_transient_missing_ally_replans_to_fresh_label_without_old_tap(self):
        self.plan_target('ally:3', 'ally:2')
        old = self.target(4.0)
        self.age_existing_stage(old)
        fresh = self.target(4.0, 'ally:2', (260, 300))
        self.assertIsNone(self.step(old, fresh))
        self.assertTrue(self.dispatch.target_list_changed)
        self.assert_no_input_or_ack()
        self.assertFalse(self.runner.queue_blocked)
        action = self.step(self.target(4.3, 'ally:2', (260, 300)))
        self.assertEqual((action.kind, action.value), ('target', 'ally:2'))
        self.tap.assert_called_once_with((260, 300))
        self.assertEqual(self.runner.metrics['inputs'], 1)
        self.assertEqual(self.controller.data['acked'], [])
        self.assertEqual(self.reports, [])
        self.assertIsNone(self.runner.target_replan_since)

    def test_persistent_ally_mismatch_still_blocks_after_bounded_grace(self):
        self.plan_target('ally:3', 'ally:3', 'ally:3')
        for now in (4.0, 5.4, 5.6):
            old = self.target(now)
            fresh = self.target(now, 'ally:2', (260, 300))
            self.step(old, fresh)
            self.assertEqual(self.runner.queue_blocked, now == 5.6)
        self.assert_no_input_or_ack()
        self.assertEqual([r['reason'] for r in self.reports], ['guarded_input_blocked'])

    def test_same_label_large_coordinate_shift_also_requires_replan(self):
        self.plan_target('ally:3', 'ally:3')
        self.assertIsNone(self.step(self.target(4.0), self.target(4.0, point=(320, 300))))
        self.assertTrue(self.dispatch.target_list_changed)
        self.tap.assert_not_called()
        self.assertIsNotNone(self.step(self.target(4.2, point=(320, 300))))
        self.tap.assert_called_once_with((320, 300))
        self.assertEqual(self.reports, [])

    def test_unknown_leader_ack_uses_original_send_deadline(self):
        action = self.step(self.leader(1.0))
        self.assertEqual(action.kind, 'confirm_leader')
        # Enabled same-stage observations are neither ACK nor retry permission.
        self.assertIsNone(self.step(self.leader(34.0)))
        self.assertFalse(self.runner.queue_blocked)
        self.step(self.frame(35.9, 'draft_unknown', verified=False))
        self.assertFalse(self.runner.queue_blocked)
        self.step(self.frame(36.0, 'draft_unknown', verified=False))
        self.assertTrue(self.runner.queue_blocked)
        self.assertEqual([r['reason'] for r in self.reports], ['screen_facts_unverified'])
        self.assertEqual(self.runner.pending[0], action)
        self.assertEqual(self.controller.data['acked'], [])
        self.tap.assert_called_once_with((600, 30))

    def test_unknown_leader_confirmation_within_deadline_does_not_latch(self):
        self.step(self.leader(1.0))
        for now in (7.1, 20.0, 35.9):
            self.step(self.frame(now, 'draft_unknown', verified=False))
        self.assertFalse(self.runner.queue_blocked)
        self.assertEqual(self.reports, [])
        self.tap.assert_called_once_with((600, 30))

    def test_first_rejected_input_starts_new_timer_despite_old_progress(self):
        self.age_existing_stage(self.leader(4.0))
        for now in (4.0, 5.9, 6.1):
            frame = self.leader(now)
            self.step(frame, {**frame, 'confirm_enabled': False})
            self.assertEqual(self.runner.queue_blocked, now == 6.1)
        self.assert_no_input_or_ack()
        self.assertEqual([r['reason'] for r in self.reports], ['guarded_input_blocked'])

    def test_successful_retry_resets_rejection_timer_without_duplicate_input(self):
        self.age_existing_stage(self.leader(4.0))
        self.step(self.leader(4.0), self.leader(4.0, confirm_enabled=False))
        action = self.step(self.leader(4.2))
        self.assertEqual(action.kind, 'confirm_leader')
        self.assertIsNone(self.runner.guard_replan_since)
        self.step(self.leader(6.3))
        self.assertFalse(self.runner.queue_blocked)
        self.assertEqual(self.reports, [])
        self.tap.assert_called_once_with((600, 30))


if __name__ == '__main__':
    unittest.main()
