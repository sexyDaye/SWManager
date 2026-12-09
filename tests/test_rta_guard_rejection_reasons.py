"""Diagnostic reasons describe the rejected condition, without weaker guards."""
import unittest
from unittest.mock import Mock
from swmanager.world_arena import Action
from swmanager.world_arena_runtime import GuardedDispatcher


class RejectionReasons(unittest.TestCase):
    def setUp(self):
        self.planned={'account':'account1','match_id':'m','stage':'turn','stage_id':'turn:1',
            'verified':True,'captured_at':100.,'actor_id':'actor:a','own_turn':True,
            'combat_state_verified':True,'selected_skill':2,'size':[1000,562],
            'controls':{'skill':{'2':[800,500]},'target':{'enemy:0':[100,100]}},
            'enemies':[{'id':'enemy:0','uid':'stable:0'}]}

    def checked(self, changes=None, action=None, stopped=False):
        frame={**self.planned,**(changes or {})}
        tap=Mock(return_value=True)
        dispatcher=GuardedDispatcher(lambda:frame,tap,lambda:100.233,lambda:stopped,max_frame_age=.75)
        result=dispatcher(action or Action('skill',2,'skill'),self.planned)
        return result,dispatcher,tap

    def test_fresh_unverified_is_not_mislabeled_as_frame_age(self):
        result,guard,tap=self.checked({'verified':False})
        self.assertFalse(result)
        self.assertTrue(guard.last_rejection.startswith('fresh_unverified'))
        self.assertEqual(guard.last_attempt['reason'],guard.last_rejection)
        tap.assert_not_called()

    def test_phase_transition_is_not_mislabeled_as_frame_age(self):
        result,guard,tap=self.checked({'stage':'animation','stage_id':'wait:1'})
        self.assertFalse(result);self.assertTrue(guard.phase_transition)
        self.assertTrue(guard.last_rejection.startswith('phase_transition'))
        tap.assert_not_called()

    def test_actor_and_turn_checks_keep_separate_exact_reasons(self):
        for changes,reason in [({'actor_id':None},'actor_unverified'),
                               ({'actor_id':'actor:b'},'actor_changed'),
                               ({'own_turn':False},'not_own_turn')]:
            result,guard,tap=self.checked(changes)
            self.assertFalse(result);self.assertTrue(guard.last_rejection.startswith(reason))
            tap.assert_not_called()

    def test_real_stale_frame_still_uses_same_age_limit(self):
        result,guard,tap=self.checked({'captured_at':99.0})
        self.assertFalse(result);self.assertEqual(guard.max_frame_age,.75)
        self.assertTrue(guard.last_rejection.startswith('frame_expired frame_age='))
        tap.assert_not_called()

    def test_missing_and_moved_targets_are_distinct(self):
        for targets,reason in [({'enemy:1':[300,100]},'target_control_missing'),
                               ({'enemy:0':[200,100]},'target_control_moved')]:
            result,guard,tap=self.checked({'controls':{'target':targets}},Action('target','enemy:0','target'))
            self.assertFalse(result);self.assertTrue(guard.target_list_changed)
            self.assertEqual(guard.last_rejection,reason)
            tap.assert_not_called()

    def test_missing_invalid_and_outside_controls_remain_blocked(self):
        for changes,reason in [({'controls':{}},'control_missing'),
                               ({'controls':{'skill':{'2':[float('nan'),500]}}},'control_invalid'),
                               ({'controls':{'skill':{'2':[1000,500]}}},'control_out_of_bounds')]:
            result,guard,tap=self.checked(changes)
            self.assertFalse(result);self.assertTrue(guard.last_rejection.startswith(reason))
            tap.assert_not_called()

    def test_stop_account_and_emergency_guards_still_block_input(self):
        for changes,reason in [({'account':'account2'},'account_mismatch'),
                               ({'paused':True},'account_paused'),
                               ({'emergency':True},'emergency_stop'),
                               ({'unresolved_transaction':True},'unresolved_transaction')]:
            result,guard,tap=self.checked(changes)
            self.assertFalse(result);self.assertEqual(guard.last_rejection,reason)
            tap.assert_not_called()
        result,guard,tap=self.checked(stopped=True)
        self.assertFalse(result);self.assertEqual(guard.last_rejection,'stopped_before_fresh_capture')
        tap.assert_not_called()

    def test_legal_fresh_input_is_still_sent_exactly_once(self):
        result,guard,tap=self.checked()
        self.assertTrue(result);tap.assert_called_once_with((800,500))
        self.assertEqual(guard.last_attempt['outcome'],'sent')
        self.assertIsNone(guard.last_attempt['reason'])


if __name__=='__main__':unittest.main()
