"""Inferas stays alive while a requested Dimension Arena run owns the screen."""
import copy
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_safety as fixture
from swmanager.vision import Observation


class BackgroundInferas(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def worker(self,n):
        w,_,_=self.f.worker(f'account{n}')
        w.rec.profile.update(size=[32,32])
        w.rec.profile['actions']['open_repeat']=[4,5]
        w.dimension_cycle.task={'enabled':True,'phase':'running','inflight':True,'automatic':True,
            'regions':['inferath'],'index':0,'count':16,'red_energy':52,'completed':{},
            'started':1234.0,'peek_at':time.time()+600,'loop':False}
        return w

    def step(self,w,state,facts,now):
        o=Observation(state,facts,{})
        w.rec.observation=o;w.streak=2
        return w.dimension_arena.tick(o,now)

    def test_request_is_accepted_for_every_account_without_changing_inferas(self):
        for n in (1,2,3):
            w=self.worker(n);before=copy.deepcopy(w.dimension_cycle.task)
            w.start_remote('batch-'+str(n),'dimension_arena',Mock())
            self.assertTrue(w.dimension_arena.active)
            self.assertEqual(w.dimension_cycle.task,before)
            self.assertEqual(w.dimension_arena.task['background_dimension'],{'started':1234.0,'region':'inferath'})

    def test_all_accounts_fold_run_arena_then_reopen_same_inferas_before_completion(self):
        for n in (1,2,3):
            w=self.worker(n);d=w.dimension_cycle;c=w.dimension_arena;done=Mock()
            w.start_remote('flow-'+str(n),'dimension_arena',done)
            self.step(w,'dimension_running',{'region':'inferath','stage':5,'count':16},0)
            self.assertEqual(w.last_action,'darena_fold_dimension')
            self.assertTrue(d.active);self.assertEqual(d.task['count'],16)
            self.assertTrue(d.task['inflight']);self.assertNotIn('user_stopped',d.task)
            self.step(w,'dungeon_home',{'menu':'basic','arena_action':'arena_world','arena_xy':[563,508]},2)
            self.assertEqual(w.last_action,'darena_arena_world')
            home=Observation('dungeon_home',{'menu':'repeat'},{})
            self.assertFalse(d.tick(home,3))  # no automatic reopening over the arena
            self.step(w,'darena_lobby',{'darena_wings':1},4)
            self.step(w,'darena_list',{},6)
            self.step(w,'darena_prep',{},8)
            with patch('swmanager.battle_log.shared'):
                self.step(w,'darena_result',{'victory':False},10)
            self.step(w,'darena_lobby',{'darena_wings':0},12)
            self.step(w,'dungeon_home',{'menu':'repeat'},14)
            self.assertEqual(w.last_action,'dimension_open_repeat')
            self.assertEqual(c.task['phase'],'return_dimension');self.assertFalse(done.called)
            self.assertFalse(self.step(w,'dimension_running',{'region':'inferath','stage':5,'count':18},20))
            self.assertEqual(done.call_args.args[1],'succeeded')
            self.assertIn('인페라스 진행창 복귀 확인',done.call_args.args[2])
            self.assertFalse(c.active);self.assertTrue(d.active)
            self.assertEqual(d.task['started'],1234.0)
            self.assertNotIn('user_stopped',d.task)

    def test_batch_finished_while_away_is_handed_to_existing_settlement(self):
        for count in (21,30):
            with self.subTest(count=count):
                w=self.worker(1);c=w.dimension_arena;d=w.dimension_cycle;done=Mock()
                w.start_remote('finished','dimension_arena',done)
                c.task['phase']='return'
                self.step(w,'dungeon_home',{'menu':'repeat'},0)
                self.assertFalse(done.called)
                finished={'region':'inferath','stage':5,'count':count,'complete_verified':count==30,
                          'energy_shortage_verified':True,'red_energy':0}
                self.assertFalse(self.step(w,'dimension_finished',finished,6))
                self.assertEqual(done.call_args.args[1],'succeeded')
                d.decide(Observation('dimension_finished',finished,{}))
                self.assertTrue(d.exiting)
                if count<30:self.assertNotIn('inferath',d.task['completed'])

    def test_no_reopen_or_unknown_timer_while_arena_owns_window(self):
        w=self.worker(1);d=w.dimension_cycle
        w.start_remote('away','dimension_arena',Mock())
        d.task['unknown_since']=time.time()-1000
        with patch.object(d,'decide') as decide:
            for state in ('unknown','darena_battle','dungeon_home','dimension_running'):
                self.assertFalse(d.tick(Observation(state,{},{}),10))
            decide.assert_not_called()
        self.assertNotIn('unknown_since',d.task);self.assertFalse(w.paused.is_set())

    def test_replaced_batch_is_never_opened_as_original(self):
        w=self.worker(1);c=w.dimension_arena;done=Mock()
        w.start_remote('old','dimension_arena',done)
        w.dimension_cycle.task['started']=9876.0
        c.task['phase']='return'
        with patch.object(w.dimension_cycle,'tick') as tick:
            self.assertFalse(self.step(w,'dungeon_home',{'menu':'basic'},0))
            tick.assert_not_called()
        self.assertEqual(done.call_args.args[1],'succeeded')
        self.assertEqual(w.dimension_cycle.task['started'],9876.0)

    def test_guards_and_inferas_settlement_are_still_respected(self):
        for kind in ('manual','emergency','purchase','settlement'):
            w=self.worker(1)
            if kind=='manual':w.store.flag(w.id,'manual_pause','user_pause')
            if kind=='emergency':w.emergency.set()
            oid=w.store.begin(w.id,'purchase','session',90,1,90) if kind=='purchase' else None
            if kind=='settlement':w.dimension_cycle.task['phase']='exit_sale'
            with self.assertRaises(ValueError):w.start_remote('blocked','dimension_arena',Mock())
            self.assertFalse(w.dimension_arena.active)
            w.store.flag(w.id,'manual_pause',False);w.emergency.clear()
            if oid:w.store.finish(oid,'cancelled')

    def test_persisted_return_keeps_batch_identity(self):
        from swmanager.dimension_arena import DimensionArenaCycle
        w=self.worker(1);w.start_remote('persisted','dimension_arena',Mock())
        w.dimension_arena.task['phase']='return_dimension';w.dimension_arena.save()
        restored=DimensionArenaCycle(w)
        self.assertIs(restored.background_dimension(),w.dimension_cycle)
        self.assertEqual(restored.task['phase'],'return_dimension')

    def test_fold_requires_matching_verified_inferas_screen(self):
        w=self.worker(1);w.start_remote('matching','dimension_arena',Mock())
        for region,stage in [('karzhan',5),('inferath',4)]:
            self.step(w,'dimension_running',{'region':region,'stage':stage},0)
            self.assertEqual(w.last_action,'')

    def test_full_engine_dispatch_folds_without_disabling_dimension(self):
        w=self.worker(1)
        w.rec.observation=Observation('dimension_running',{'region':'inferath','stage':5,'count':16},{})
        w.start_remote('engine','dimension_arena',Mock())
        for now in (0,.1,2,2.1):w.tick(now)
        self.assertEqual(w.last_action,'darena_fold_dimension')
        self.assertTrue(w.dimension_cycle.active)
        self.assertTrue(w.dimension_cycle.task['inflight'])
