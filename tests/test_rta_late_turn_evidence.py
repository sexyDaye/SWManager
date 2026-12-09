import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from swmanager.world_arena import Action
from swmanager.world_arena_live import WorldCycle


class LateTurnEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.c=object.__new__(WorldCycle)
        self.c.w=SimpleNamespace(id='account1',cfg={'data_dir':'offline-evidence'})
        self.c.evidence_number=0;self.c.evidence_futures=[];self.c.last_evidence_stage=None
        self.c.adapter=SimpleNamespace(metrics={},last_frames=[])
        self.action=Action('target','enemy:hp:0','match:turn118:target')
        self.fresh={'account':'account1','match_id':'match','stage':'turn','stage_id':'turn118',
                    'captured_at':100.2,'selected_skill':1,'target_fallback':'visible_enemy_hp',
                    'controls':{'target':{'enemy:hp:0':[912,317]}}}
        self.c.runtime=SimpleNamespace(metrics={'inputs':305,'stalls':0},
            pending=(self.action,100.,('match','turn','turn118')),
            dispatch=SimpleNamespace(last_dispatched_facts=self.fresh),
            controller=SimpleNamespace(data={'selection':{'slot':1},'acked':['old-skill']}))
        self.image=Mock();self.calls=[]
        self.pool=Mock()
        self.pool.submit.side_effect=lambda *args:self.calls.append(args) or SimpleNamespace(done=lambda:True)
        self.guard=patch('swmanager.world_arena_live.FRAME_POOL',self.pool)
        self.guard.start();self.addCleanup(self.guard.stop)

    def record(self,stage_id='turn118',action=True,stage='turn'):
        f={**self.fresh,'stage':stage,'stage_id':stage_id,'captured_at':100.}
        self.c.record_frame_evidence(self.image,f,self.action if action else None)

    def test_final_turn_after_128_opening_events_is_still_saved(self):
        self.c.evidence_number=128
        self.record()
        self.assertEqual(self.calls[-1][1].name,'tail-000')
        self.assertEqual(self.calls[-1][3]['stage_id'],'turn118')
        self.record('result',stage='result')
        self.assertEqual(self.calls[-1][1].name,'0130')

    def test_opening_and_tail_slots_remain_bounded(self):
        for number in range(1,400):self.record('turn'+str(number))
        names={str(args[1]) for args in self.calls}
        self.assertEqual(len(names),128+64)
        self.assertIn('0001',{args[1].name for args in self.calls})
        self.assertEqual(self.calls[-1][3]['sequence'],399)

    def test_metadata_keeps_planned_image_facts_and_distinct_guard_facts(self):
        self.record()
        data=self.calls[-1][3]
        self.assertEqual(data['frame']['captured_at'],100.)
        self.assertEqual(data['dispatch_frame']['captured_at'],100.2)
        self.assertEqual(data['pending_input']['value'],'enemy:hp:0')
        self.assertEqual(data['pending_input']['sent_at'],100.)
        self.assertEqual(data['frame']['target_fallback'],'visible_enemy_hp')
        self.assertEqual(data['frame']['controls']['target']['enemy:hp:0'],[912,317])

    def test_backpressure_still_limits_outstanding_jobs_and_never_inputs(self):
        self.c.evidence_futures=[SimpleNamespace(done=lambda:False),SimpleNamespace(done=lambda:False)]
        self.record()
        self.pool.submit.assert_not_called();self.image.copy.assert_not_called()
        self.assertEqual(self.c.evidence_number,0)

    def test_unchanged_no_action_frame_does_not_record_again(self):
        self.record(action=False)
        self.record(action=False)
        self.assertEqual(len(self.calls),1)


if __name__=='__main__':unittest.main()
