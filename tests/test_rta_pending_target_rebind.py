import unittest
from unittest.mock import Mock
from swmanager.world_arena import Controller
from swmanager.world_arena_runtime import LocalRunner, GuardedDispatcher


class PendingTargetRebindTests(unittest.TestCase):
    def setUp(self):
        self.c=Controller('account1',list('abcdefghij'))
        self.c.budget.reserve('match',30)
        self.c.data['selection']={'token':'match:turn1','slot':1,'skill_id':1005}
        self.c.plan=lambda f,t:(self.c.emit('target',f['enemies'][0]['id'],f['match_id']+':'+f['stage_id']+':target')
                                if f.get('stage')=='turn' else None)
        self.clock=1.;self.capture=Mock();self.tap=Mock(return_value=True);self.reports=[]
        self.dispatch=GuardedDispatcher(self.capture,self.tap,lambda:self.clock,lambda:False)
        self.r=LocalRunner(self.c,self.dispatch,self.reports.append)
        self.r.allow_target_probes=False

    def frame(self,t,raw='enemy:hp:0',uid='tracked:A',**changes):
        return {**dict(account='account1',match_id='match',stage='turn',stage_id='turn1',
            verified=True,combat_state_verified=True,own_turn=True,captured_at=t,
            actor_id='a',selected_skill=1,size=(1000,562),
            target_fallback='visible_enemy_hp' if raw.startswith('enemy:hp:') else None,
            enemies=[{'id':raw,'uid':uid,'hp':.6}],
            controls={'target':{raw:[100,100]}},valid_skill_targets={1005:[raw]}),**changes}

    def step(self,frame,fresh=None):
        self.clock=frame['captured_at'];self.capture.return_value=frame if fresh is None else fresh
        return self.r.step(frame,self.clock)

    def begin(self,uid='tracked:A'):
        action=self.step(self.frame(1.,uid=uid))
        self.assertEqual(action.value,'enemy:hp:0')
        self.assertEqual(self.tap.call_count,1)
        return action

    def test_same_uid_hp_to_arrow_rebind_uses_fresh_coordinates(self):
        original=self.begin()
        arrow=self.frame(1.7,'enemy:1',controls={'target':{'enemy:1':[300,120]}})
        rebound=self.step(arrow)
        self.assertEqual((rebound.kind,rebound.value,rebound.token),('target','enemy:1',original.token))
        self.assertEqual(self.tap.call_args.args,((300,120),))
        self.assertEqual(self.r.pending[1],1.7)
        self.assertEqual(self.r.pending_target_started,1.)
        self.assertEqual(self.r.retries[original.token],1)
        self.assertFalse(self.reports)

    def test_final_guard_layout_change_can_rebind_same_uid_without_waiting_12_seconds(self):
        original=self.begin()
        rebound=self.step(self.frame(1.7),self.frame(1.7,'enemy:0',controls={'target':{'enemy:0':[310,130]}}))
        self.assertEqual((rebound.value,rebound.token),('enemy:0',original.token))
        self.assertEqual(self.tap.call_count,2) # The rejected old-label attempt never tapped.
        self.assertEqual(self.tap.call_args.args,((310,130),))
        self.assertFalse(self.reports)

    def test_enemy_appearing_after_the_tap_stops_the_rebind(self):
        # 2026-11-25 옥절 5d53cbf1 turn 143: planned with one enemy bar visible; a second
        # (lower HP) enemy appeared before the acknowledgement. No rebind to the old target.
        self.begin()
        grown=self.frame(1.7,'enemy:1',controls={'target':{'enemy:0':[200,120],'enemy:1':[300,120]}},
                         enemies=[{'id':'enemy:0','uid':'tracked:B','hp':.3},{'id':'enemy:1','uid':'tracked:A','hp':.6}],
                         target_fallback=None,valid_skill_targets={1005:['enemy:0','enemy:1']})
        self.assertIsNone(self.r.rebind_pending_target(self.r.pending[0],grown,1.7,self.r.pending[2]))

    def test_no_uid_cannot_rebind_from_raw_id_or_position(self):
        self.begin(uid=None)
        self.assertIsNone(self.step(self.frame(1.7,'enemy:0',uid=None)))
        self.assertEqual(self.tap.call_count,1)
        self.assertEqual(self.r.pending[0].value,'enemy:hp:0')

    def test_mismatched_or_ambiguous_context_cannot_rebind(self):
        changes=(
            {'account':'account2'}, {'match_id':'other'}, {'stage_id':'turn2'},
            {'actor_id':'b'}, {'selected_skill':2}, {'verified':False},
            {'combat_state_verified':False}, {'own_turn':False}, {'paused':True},
            {'enemies':[{'id':'enemy:0','uid':'other','hp':.6}]},
            {'enemies':[{'id':'enemy:0','uid':'tracked:A','hp':.6},{'id':'enemy:1','uid':'tracked:A','hp':.5}]},
            {'enemies':[{'id':'enemy:0','uid':'tracked:A','hp':0,'alive':False}]},
            {'valid_skill_targets':{1005:[]}},
        )
        for changed in changes:
            with self.subTest(changed=changed):
                self.setUp();action=self.begin()
                frame=self.frame(1.7,'enemy:0',**changed);self.clock=1.7;self.capture.return_value=frame
                self.assertIsNone(self.r.rebind_pending_target(action,frame,1.7,('match','turn','turn1')))
                self.assertEqual(self.tap.call_count,1)

    def test_same_raw_id_cannot_retry_a_different_tracked_enemy(self):
        self.begin()
        self.assertIsNone(self.step(self.frame(1.7,uid='tracked:B')))
        self.assertEqual(self.tap.call_count,1)

    def test_rebind_guard_rejects_uid_change_between_plan_and_capture(self):
        self.begin()
        self.assertIsNone(self.step(self.frame(1.7,'enemy:0'),self.frame(1.7,'enemy:0',uid='tracked:B')))
        self.assertEqual(self.tap.call_count,1)
        self.assertEqual(self.r.retries,{} )

    def test_rebind_guard_requires_unique_fresh_uid_and_current_skill_mask(self):
        for change in ({'valid_skill_targets':{1005:[]}},
                       {'enemies':[{'id':'enemy:0','uid':'tracked:A','hp':.6},{'id':'enemy:1','uid':'tracked:A','hp':.5}]}):
            with self.subTest(change=change):
                self.setUp();self.begin()
                self.step(self.frame(1.7,'enemy:0'),self.frame(1.7,'enemy:0',**change))
                self.assertEqual(self.tap.call_count,1)
                self.assertEqual(self.r.retries,{})

    def test_rebind_total_retries_and_original_deadline_do_not_increase(self):
        original=self.begin()
        self.step(self.frame(1.7,'enemy:0'))
        self.step(self.frame(2.4,'enemy:0'))
        self.step(self.frame(3.1,'enemy:1'))
        self.assertEqual(self.tap.call_count,3)
        self.assertEqual(self.r.retries[original.token],2)
        self.assertEqual(self.r.pending[1],2.4)
        self.assertEqual(self.r.pending_target_started,1.)
        self.step(self.frame(12.9,'enemy:0'))
        self.assertFalse(self.reports)
        self.step(self.frame(13.,'enemy:0'))
        self.assertEqual(self.tap.call_count,3)
        self.assertEqual([r['reason'] for r in self.reports],['input_ack_timeout'])

    def test_late_first_retry_is_not_sent_after_original_deadline(self):
        self.begin()
        self.step(self.frame(13.))
        self.assertEqual(self.tap.call_count,1)
        self.assertEqual([r['reason'] for r in self.reports],['input_ack_timeout'])

    def test_retry_and_rebind_cadence_remain_at_least_point_six_seconds(self):
        for rebound in (False,True):
            with self.subTest(rebound=rebound):
                self.setUp();self.begin()
                raw='enemy:0' if rebound else 'enemy:hp:0'
                self.step(self.frame(1.7,raw))
                self.assertEqual(self.tap.call_count,2)
                self.step(self.frame(1.75,raw));self.step(self.frame(2.25,raw))
                self.assertEqual(self.tap.call_count,2)
                self.step(self.frame(2.35,raw))
                self.assertEqual(self.tap.call_count,3)
                self.assertEqual(self.r.pending_target_started,1.)

    def test_unknown_frame_deadline_also_uses_first_target_send(self):
        self.begin();self.step(self.frame(1.7,'enemy:0'))
        self.step(self.frame(13.,'enemy:0',verified=False))
        self.assertEqual(self.tap.call_count,2)
        self.assertEqual([r['reason'] for r in self.reports],['screen_facts_unverified'])

    def test_scene_transition_ack_does_not_block_a_new_turn_action(self):
        original=self.begin()
        self.step(self.frame(1.7,stage='animation',stage_id='wait1',own_turn=False))
        self.assertIsNone(self.r.pending)
        self.assertIn(original.token,self.c.data['acked'])
        new=self.step(self.frame(2.,'enemy:0',stage_id='turn2'))
        self.assertEqual(new.kind,'target');self.assertNotEqual(new.token,original.token)
        self.assertEqual(self.tap.call_count,2)


if __name__=='__main__':unittest.main()
