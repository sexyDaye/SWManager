"""2026-11-21: ranked World Arena re-aims on the fresh pre-tap frame (same rule as challenge/SWC)."""
import unittest
from unittest.mock import Mock
from swmanager.world_arena import Action
from swmanager.world_arena_runtime import GuardedDispatcher


class RankedReaim(unittest.TestCase):
    def setUp(self):
        self.planned={'account':'account1','match_id':'m','stage':'turn','stage_id':'turn:1',
            'verified':True,'captured_at':100.,'actor_id':'actor:a','own_turn':True,
            'combat_state_verified':True,'selected_skill':1,'size':[1000,562],
            'controls':{'target':{'enemy:0':[100,100],'enemy:1':[600,100]}},
            'enemies':[{'id':'enemy:0','uid':'u0'},{'id':'enemy:1','uid':'u1'}]}

    def guard(self,better):
        frame=dict(self.planned)
        tap=Mock(return_value=True)
        g=GuardedDispatcher(lambda:frame,tap,lambda:100.2,lambda:False,max_frame_age=.75)
        g.reaim=lambda fresh:better
        return g,tap

    def test_fresh_frame_with_a_lower_enemy_replans_instead_of_tapping(self):
        g,tap=self.guard('enemy:1')
        self.assertFalse(g(Action('target','enemy:0','m:turn:1:target'),self.planned))
        self.assertTrue(g.target_list_changed)
        self.assertTrue(g.last_rejection.startswith('target_reaimed'))
        tap.assert_not_called()
        # Only once per turn token: the replanned tap is not blocked again.
        self.assertTrue(g(Action('target','enemy:0','m:turn:1:target'),self.planned))
        tap.assert_called_once()

    def test_same_target_taps_at_once(self):
        g,tap=self.guard('enemy:0')
        self.assertTrue(g(Action('target','enemy:0','m:turn:1:target'),self.planned))
        tap.assert_called_once()

    def test_retry_of_a_sent_target_is_never_redirected(self):
        g,tap=self.guard('enemy:0')
        self.assertTrue(g(Action('target','enemy:0','m:turn:1:target'),self.planned))
        g.reaim=lambda fresh:'enemy:1'
        self.assertTrue(g(Action('target','enemy:0','m:turn:1:target'),self.planned))
        self.assertEqual(tap.call_count,2)

    def test_no_hook_keeps_previous_behaviour(self):
        g,tap=self.guard(None);g.reaim=None
        self.assertTrue(g(Action('target','enemy:0','m:turn:1:target'),self.planned))


if __name__=='__main__':
    unittest.main()
