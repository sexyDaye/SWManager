import importlib.util
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
STAGE=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from rta_local.entry import LobbyEntry
from swmanager.world_arena import Action,Controller,MatchJournal
from swmanager.world_arena_live import WorldCycle,day
from swmanager.world_arena_runtime import LocalRunner


class ResultEntryRegression(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cycle=WorldCycle.__new__(WorldCycle)
        self.cycle.w=SimpleNamespace(id='account1',cfg={'input_backend':'mumu_direct'},pause=Mock())
        self.cycle.task={
            'start_requested':{'batch':30,'until_empty':True,'at':1793874000},
            'batch_request':{'id':'existing','account':'account1','after_rowid':0,'limit':30,'until_empty':True},
            'automation_blocked':False,'live_verified':False,'offline_verified':False,
            'no_more_matches':True,'runtime_revision':2}
        self.cycle.runtime=LocalRunner(Controller('account1',list('abcdefghij'),planner=object()),
                                       Mock(return_value=True),Mock(),Mock(return_value=True))
        self.cycle.stopped=Mock(return_value=False)
        self.cycle.record_wings=Mock()
        self.cycle.facts=Mock()
        self.cycle.save=Mock()
        self.cycle.begin_batch=Mock(side_effect=AssertionError('Result reconciliation must not readmit a batch'))
        self.cycle.lobby_entry=SimpleNamespace(describe=Mock(return_value=None),
            tick=Mock(side_effect=AssertionError('In-flight result entered navigation')))
        self.cycle.journal=MatchJournal(Path(self.tmp.name)/'journal.sqlite3')
        self.addCleanup(self.cycle.journal.db.close)
        self.controller=self.cycle.runtime.controller
        self.match='b2d12ae44bef4577ac0b1101970e2c9c'

    def transient(self,stage='unknown',verified=False,account='account1'):
        return {'account':account,'match_id':self.match,'stage':stage,'stage_id':stage,
                'verified':verified,'captured_at':10}

    def test_recorded_result_close_transient_then_exact_one_wing_settlement(self):
        self.controller.budget.reserve(self.match,18)
        self.controller.budget.data['pending']['queued_day']=day()
        self.controller.data['deferred_result']={'match_id':self.match,'result':'defeat'}
        token=self.match+':result:close'
        self.controller.data['pending_action']={'kind':'close_result','value':None,'token':token}
        self.cycle.runtime.pending=(Action('close_result',None,token),9,(self.match,'result','result'))
        before=self.controller.budget.data['pending']
        result=self.controller.data['deferred_result']
        ack=self.controller.data['pending_action']
        request=self.cycle.task['start_requested']
        self.cycle.facts.return_value=self.transient()
        self.assertFalse(self.cycle.process_start(None,10))
        self.assertIs(self.controller.budget.data['pending'],before)
        self.assertIs(self.controller.data['deferred_result'],result)
        self.assertIs(self.controller.data['pending_action'],ack)
        self.assertIs(self.cycle.task['start_requested'],request)
        self.cycle.w.pause.assert_not_called()
        self.cycle.facts.return_value={**self.transient('lobby',True),'wings':17}
        self.assertTrue(self.cycle.process_start(None,11))
        self.assertIsNone(self.controller.budget.data['pending'])
        self.assertIsNone(self.controller.data['deferred_result'])
        self.assertIsNone(self.controller.data['pending_action'])
        self.assertIsNone(self.cycle.runtime.pending)
        self.assertEqual(self.controller.budget.data['completed'],1)
        self.assertEqual(self.cycle.journal.db.execute(
            'select id,result,before_wings,after_wings from rta_matches').fetchall(),
            [(self.match,'defeat',18,17)])
        self.cycle.begin_batch.assert_not_called()
        self.assertFalse(self.cycle.task['live_verified'])
        self.assertFalse(self.cycle.task['offline_verified'])
        self.assertFalse(self.cycle.task['automation_blocked'])
        self.assertTrue(self.cycle.task['no_more_matches'])
        self.assertIs(self.cycle.task['start_requested'],request)

    def test_any_pending_component_prevents_navigation_on_unknown_frame(self):
        for kind in ('budget','deferred','saved_ack','runtime_ack'):
            with self.subTest(kind=kind):
                self.controller.budget.data['pending']=None
                self.controller.data['deferred_result']=None
                self.controller.data['pending_action']=None
                self.cycle.runtime.pending=None
                if kind=='budget':
                    self.controller.budget.data['pending']={'id':self.match,'before':18}
                elif kind=='deferred':
                    self.controller.data['deferred_result']={'match_id':self.match,'result':'defeat'}
                elif kind=='saved_ack':
                    self.controller.data['pending_action']={'kind':'close_result','token':self.match+':result:close'}
                else:
                    self.cycle.runtime.pending=(Action('close_result',None,self.match+':result:close'),9,())
                self.cycle.facts.return_value=self.transient()
                self.assertFalse(self.cycle.process_start(None,10))
        self.cycle.lobby_entry.tick.assert_not_called()

    def test_unverified_or_wrong_account_lobby_does_not_release_runtime(self):
        self.controller.budget.reserve(self.match,18)
        for frame in (self.transient('lobby'),self.transient('lobby',True,'account2')):
            self.cycle.facts.return_value=frame
            self.assertFalse(self.cycle.process_start(None,10))
        self.cycle.begin_batch.assert_not_called()

    def test_pending_queue_spectator_notice_yields_to_existing_no_handler(self):
        self.controller.budget.reserve(self.match,18)
        token=self.match+':queue'
        self.controller.data['pending_action']={'kind':'queue','value':None,'token':token}
        self.cycle.runtime.pending=(Action('queue',None,token),9,(self.match,'lobby','lobby'))
        frame=self.transient('spectator_notice',True)
        self.cycle.facts.return_value=frame
        self.assertFalse(self.cycle.process_start(None,10))
        action=self.cycle.runtime.step(frame,10)
        self.assertEqual((action.kind,action.value),('decline_spectator',False))
        self.assertEqual(self.controller.budget.data['pending']['id'],self.match)
        self.cycle.begin_batch.assert_not_called()

    def test_idle_request_still_uses_existing_entry_route(self):
        self.cycle.lobby_entry.tick=Mock(return_value=True)
        self.cycle.facts.return_value=self.transient()
        self.assertTrue(self.cycle.process_start(None,10))
        self.cycle.lobby_entry.tick.assert_called_once_with(self.cycle,None)

    def result_pending(self):
        self.controller.budget.reserve(self.match,18)
        self.controller.budget.data['pending']['queued_day']=day()
        self.controller.data['deferred_result']={'match_id':self.match,'result':'defeat'}
        token=self.match+':result:close'
        self.controller.data['pending_action']={'kind':'close_result','value':None,'token':token}
        self.cycle.runtime.pending=(Action('close_result',None,token),9,(self.match,'result','result'))

    def test_verified_magic_shop_return_then_lobby_preserves_and_settles_result(self):
        self.result_pending()
        image=Image.new('RGB',(1000,562))
        worker=self.cycle.w
        worker.operation=None
        worker.history=[]
        worker.store=SimpleNamespace(unresolved=Mock(return_value=[]))
        worker.device=SimpleNamespace(capture=Mock(return_value=image),tap=Mock())
        worker.rec=SimpleNamespace(
            profile={'size':[1000,562],'actions':{'close_magic_shop':[931,40]}},
            navigation=SimpleNamespace(facts=Mock(return_value={})),
            arena=SimpleNamespace(facts=Mock(return_value={})),
            recognize=Mock(return_value=SimpleNamespace(state='dungeon_return',facts={'action':'close_magic_shop'})))
        entry=LobbyEntry.__new__(LobbyEntry)
        entry.w=worker
        entry.spec={}
        self.cycle.lobby_entry=entry
        self.cycle.facts.return_value=self.transient()
        self.assertEqual(entry.describe(image)['action'],'rta_exit_close_magic_shop')
        self.assertTrue(self.cycle.process_start(image,10))
        worker.device.tap.assert_called_once_with((931,40))
        self.assertGreater(self.cycle.task['start_requested']['at'],1793874000)
        self.assertEqual(self.controller.budget.data['pending']['before'],18)
        self.assertEqual(self.controller.data['deferred_result']['result'],'defeat')
        self.assertIsNotNone(self.controller.data['pending_action'])
        self.cycle.facts.return_value={**self.transient('lobby',True),'wings':17}
        self.assertTrue(self.cycle.process_start(image,11))
        self.assertEqual(self.controller.budget.data['completed'],1)
        self.assertEqual(self.cycle.journal.db.execute('select before_wings,after_wings from rta_matches').fetchall(),[(18,17)])
        self.cycle.begin_batch.assert_not_called()

    def test_known_idle_route_requires_matching_result_and_only_close_ack(self):
        self.result_pending()
        self.cycle.facts.return_value=self.transient()
        self.cycle.lobby_entry.describe.return_value={'stage':'shop','action':'rta_exit_close_shop','xy':[1,1]}
        for invalid in ('result_match','saved_ack','runtime_ack'):
            with self.subTest(invalid=invalid):
                self.controller.data['deferred_result']={'match_id':self.match,'result':'defeat'}
                self.controller.data['pending_action']={'kind':'close_result','token':self.match+':result:close'}
                self.cycle.runtime.pending=None
                if invalid=='result_match':
                    self.controller.data['deferred_result']['match_id']='other'
                elif invalid=='saved_ack':
                    self.controller.data['pending_action']={'kind':'target','token':self.match+':turn:target'}
                else:
                    self.cycle.runtime.pending=(Action('target','enemy:0',self.match+':turn:target'),9,())
                self.assertFalse(self.cycle.process_start(None,10))
        self.cycle.lobby_entry.tick.assert_not_called()

    def test_combat_and_service_routes_never_use_post_result_idle_exception(self):
        self.result_pending()
        self.cycle.lobby_entry.describe.return_value={'stage':'shop','action':'rta_exit_close_shop','xy':[1,1]}
        for stage in ('turn','turn_pending','matching','pick','ban','leader','result','spectator_notice'):
            self.cycle.facts.return_value=self.transient(stage,True)
            self.assertFalse(self.cycle.process_start(None,10))
        self.cycle.lobby_entry.describe.assert_not_called()
        self.cycle.facts.return_value=self.transient()
        old_at=self.cycle.task['start_requested']['at']
        for action in ('rta_open_completed_dungeon','rta_service_completed_dungeon',
                       'rta_exit_close_repeat_world','rta_exit_cancel_preparation'):
            self.cycle.lobby_entry.describe.return_value={'stage':'finished','action':action,'xy':[1,1]}
            self.assertFalse(self.cycle.process_start(None,10))
        self.assertEqual(self.cycle.task['start_requested']['at'],old_at)
        self.cycle.lobby_entry.tick.assert_not_called()


if __name__=='__main__':
    unittest.main(verbosity=2)
