"""Completed dungeon overlays return directly to the same World Arena batch."""
import time
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

from PIL import Image
import test_world_arena_all_20261114 as world_fixture
import test_safety as safety
import test_rta_dungeon_recharge as recharge
from swmanager.vision import Observation

ROOT=Path(__file__).resolve().parents[1]


class SameLobby(unittest.TestCase):
    def setUp(self):
        self.f=world_fixture.AllWorldArena();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def begin(self,fixture):
        c=fixture.c;fixture.f['account']=c.w.id
        c.request_batch_start(30,until_empty=True);c.begin_batch(fixture.f,30,until_empty=True)
        c.task.pop('start_requested',None)
        return c

    def test_all_accounts_keep_batch_and_budget_and_resume_without_entry(self):
        for fixture in self.f.fixtures:
            c=self.begin(fixture);batch=dict(c.task['batch_request']);budget=dict(c.runtime.controller.budget.data)
            c.start_dungeon_service('opening',origin='world_lobby')
            self.assertEqual(c.task['dungeon_service']['world_batch_id'],batch['id'])
            c.runtime.queue_blocked=True
            c.finish_dungeon_service(lobby_verified=True)
            self.assertNotIn('start_requested',c.task)
            self.assertNotIn('dungeon_service',c.task)
            self.assertEqual(c.task['batch_request'],batch)
            self.assertEqual(c.runtime.controller.budget.data,budget)
            self.assertFalse(c.runtime.queue_blocked);self.assertTrue(c.active)

    def test_explicit_stop_is_not_overridden_by_overlay_completion(self):
        c=self.begin(self.f.fixtures[0]);c.start_dungeon_service('opening',origin='world_lobby')
        c.stop_validation();c.finish_dungeon_service(lobby_verified=True)
        self.assertTrue(c.task['no_more_matches']);self.assertTrue(c.runtime.queue_blocked)
        self.assertNotIn('start_requested',c.task)

    def test_unexpected_outside_screen_reenters_same_wing_drain_request(self):
        c=self.begin(self.f.fixtures[0]);batch=dict(c.task['batch_request'])
        c.start_dungeon_service('opening',origin='world_lobby');c.finish_dungeon_service()
        self.assertTrue(c.task['start_requested']['return_from_dungeon'])
        self.assertTrue(c.task['start_requested']['until_empty'])
        self.assertEqual(c.task['batch_request'],batch)

    def test_existing_entry_request_is_retained_and_extended(self):
        c=self.begin(self.f.fixtures[0]);c.task['start_requested']={'batch':30,'until_empty':True,'at':100.0}
        c.start_dungeon_service('opening');c.task['dungeon_service']['at']=time.time()-10
        c.finish_dungeon_service(lobby_verified=True)
        self.assertGreater(c.task['start_requested']['at'],109)
        self.assertTrue(c.task['start_requested']['until_empty'])

    def test_late_rendered_reward_is_saved_even_when_result_stage_is_unchanged(self):
        path=ROOT/'data-runtime/world-arena-evidence/08b4705341164a38a788db83b8e7d0c5/0078.jpg'
        if not path.exists():self.skipTest('result frame required')
        c=self.f.fixtures[0].c;c.w.cfg={**c.w.cfg,'data_dir':self.f.fixtures[0].tmp.name}
        c.evidence_number=0;c.evidence_futures=[];c.last_evidence_stage=None
        c.adapter.metrics={};c.adapter.last_frames=[];c.runtime.dispatch.last_attempt=None
        frame={'account':'account1','match_id':'same-game','stage':'result','stage_id':'same-result','verified':True}
        future=Mock();future.done.return_value=True
        with patch('swmanager.world_arena_live.FRAME_POOL.submit',return_value=future) as submit:
            c.record_frame_evidence(Image.new('RGB',(1920,1080)),frame,None)
            with Image.open(path) as im:
                c.record_frame_evidence(im.convert('RGB'),frame,None)
                c.record_frame_evidence(im.convert('RGB'),frame,None)
            self.assertEqual(submit.call_count,2)
            self.assertTrue(submit.call_args.args[3]['honor_reward_visible'])


class OverlayFlow(unittest.TestCase):
    def setUp(self):
        self.f=safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.w.rec.profile.update(size=[32,32])
        self.w.rec.profile['actions']['close_repeat_world']=[4,5]
        self.service={'phase':'preparing','at':time.time(),'target':'dragon','origin':'world_lobby'}
        self.w.world_cycle=Mock(task={'dungeon_service':self.service},active=False)

    def test_restarted_running_overlay_is_folded_even_without_a_preparation_frame(self):
        for index,phase in enumerate(('opening','preparing','settling','started')):
            self.service['phase']=phase;self.w.streak=2
            o=Observation('running',{'dungeon':'dragon','battle_supported':True,'energy':'150'},{})
            self.w.rec.observation=o
            self.assertTrue(self.w.rta_dungeon_service_holds(self.service,o,10+index*3))
            self.assertEqual(self.service['phase'],'folding')
            self.assertEqual(self.w.last_action,'close_repeat_world')

    def test_folding_verifies_world_lobby_before_completing(self):
        self.service['phase']='folding'
        self.w.world_cycle.facts.return_value={'verified':True,'stage':'lobby'}
        self.w.rta_dungeon_service_holds(self.service,Observation('unknown',{},{}),10)
        self.w.world_cycle.finish_dungeon_service.assert_called_once_with(lobby_verified=True)

    def test_unverified_screen_does_not_enable_queue_or_drop_service(self):
        self.service['phase']='folding';self.w.world_cycle.facts.return_value={'verified':False,'stage':'lobby'}
        self.w.rta_dungeon_service_holds(self.service,Observation('unknown',{},{}),10)
        self.w.world_cycle.finish_dungeon_service.assert_not_called()

    def test_new_preparation_requires_matching_supported_dungeon(self):
        self.service['phase']='preparing';self.w.streak=2
        for facts in ({'dungeon':'death','battle_supported':True},{'dungeon':'dragon','battle_supported':False}):
            o=Observation('running',facts,{});self.w.rec.observation=o
            self.w.rta_dungeon_service_holds(self.service,o,10)
        self.assertEqual(self.w.last_action,'')
        self.assertEqual(self.service['phase'],'preparing')


class RestartPolicy(unittest.TestCase):
    def test_restart_still_requires_fifty_energy(self):
        for energy,action in ((49,'close_repeat_world'),(50,'restart')):
            f=recharge.RtaDungeonRechargeTests();f.setUp();self.addCleanup(f.doCleanups)
            f.w.account['recharge']['enabled']=False
            f.finish({**recharge.FINISHED,'energy':str(energy),'energy_shortage':None})
            self.assertEqual(f.w.last_action,action)

    def test_confirmed_recharge_uses_new_energy_despite_old_shortage_caption(self):
        f=recharge.RtaDungeonRechargeTests();f.setUp();self.addCleanup(f.doCleanups)
        f.service['charged']=True
        f.finish({**recharge.FINISHED,'energy':'301'})
        self.assertEqual(f.w.last_action,'restart')
        self.assertEqual(f.service['phase'],'preparing')
