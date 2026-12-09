"""Explicit local batches: authorization is not certification; results are durable."""
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swmanager.dashboard import Dashboard
from swmanager.reports import account_summary
from swmanager.world_arena import Controller, MatchJournal
from swmanager.world_arena_live import WorldCycle
from swmanager.world_arena_runtime import LocalRunner


class RequestBatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.journal=MatchJournal(Path(self.tmp.name)/'rta.sqlite3');self.addCleanup(self.journal.db.close)
        self.c=WorldCycle.__new__(WorldCycle)
        self.c.w=SimpleNamespace(id='account1',cfg={'world_arena_validation_accounts':['account1']},history=[])
        self.c.task={'automation_blocked':True,'live_verified':False,'input_fault':'old_failure'}
        self.c.adapter=SimpleNamespace(capabilities=WorldCycle.REQUIRED_FACTS,offline_verified=False)
        controller=Controller('account1',list('abcdefghij'),planner=object())
        self.c.runtime=LocalRunner(controller,Mock(return_value=True),Mock(),Mock(return_value=True))
        self.c.journal=self.journal;self.c.save=Mock();self.c.stopped=Mock(return_value=False)
        self.c.fresh_facts=Mock(side_effect=AssertionError('UI must not capture'))
        self.f={'account':'account1','verified':True,'stage':'lobby','wings':30}

    def begin(self,limit=30):
        self.c.request_batch_start(limit)
        self.c.begin_batch(self.f,limit)
        self.c.task.pop('start_requested',None)

    def record(self,match,day='2026-11-03',account='account1'):
        self.journal.record(match,account,day,'victory',30,29)

    def test_explicit_start_saves_only_intent_before_worker_admission(self):
        self.c.request_batch_start()
        self.assertTrue(self.c.task['automation_blocked'])
        self.assertFalse(self.c.task['live_verified']);self.assertFalse(self.c.adapter.offline_verified)
        self.assertFalse(self.c.active);self.c.fresh_facts.assert_not_called()
        self.assertEqual(self.c.task['start_requested']['batch'],30)

    def test_new_explicit_request_archives_old_navigation_gate_without_erasing_match_state(self):
        self.c.task['entry_pending']={'stage':'arena_home_basic','action':'rta_open_world','sent_at':1}
        self.c.runtime.controller.budget.data['pending']={'id':'old-match','before':30}
        self.c.request_batch_start()
        self.assertNotIn('entry_pending',self.c.task)
        self.assertEqual(self.c.task['entry_history'][0]['released_by'],'explicit_batch_start')
        self.assertEqual(self.c.runtime.controller.budget.data['pending']['id'],'old-match')
        self.assertTrue(self.c.task['automation_blocked'])

    def test_explicit_retry_of_faulted_active_request_waits_for_current_match_instead_of_staying_blocked(self):
        self.begin();self.c.task.update(no_more_matches=True,input_fault='input_ack_timeout')
        self.c.runtime.controller.budget.reserve('inflight',20)
        self.c.request_batch_start();self.assertIn('start_requested',self.c.task)
        self.c.facts=Mock(return_value={'account':'account1','verified':True,'stage':'pick'})
        self.assertFalse(self.c.process_start(None,1))
        self.assertEqual(self.c.runtime.controller.budget.data['pending']['id'],'inflight')

    def test_worker_unblocks_explicit_batch_without_forging_certification(self):
        self.begin()
        self.assertTrue(self.c.active);self.assertFalse(self.c.task['automation_blocked'])
        self.assertFalse(self.c.task['live_verified']);self.assertFalse(self.c.adapter.offline_verified)
        self.assertEqual(self.c.runtime.controller.budget.data['limit'],30)
        self.assertEqual(self.c.task['fault_history'][0]['reason'],'old_failure')
        self.assertEqual(self.c.task['fault_history'][0]['resumed_by'],'explicit_local_batch')

    def test_legacy_start_remains_blocked_without_explicit_batch(self):
        with self.assertRaisesRegex(ValueError,'차단'):self.c.request_start(True)
        self.assertFalse(self.c.active)

    def test_worker_rejects_unverified_wrong_account_non_lobby_or_unknown_wings(self):
        for update in ({'verified':False},{'account':'account2'},{'stage':'pick'},{'wings':None}):
            with self.subTest(update=update),self.assertRaises(ValueError):
                self.c.begin_batch({**self.f,**update},30)
            self.assertTrue(self.c.task['automation_blocked'])

    def test_zero_wings_never_unblocks_or_reserves(self):
        with self.assertRaisesRegex(ValueError,'날개'):self.c.begin_batch({**self.f,'wings':0},30)
        self.assertTrue(self.c.task['automation_blocked'])
        self.assertIsNone(self.c.runtime.controller.budget.data['pending'])

    def test_stop_changed_after_intent_prevents_admission(self):
        self.c.request_batch_start();self.c.stopped.return_value=True
        with self.assertRaisesRegex(ValueError,'정지'):self.c.begin_batch(self.f,30)
        self.assertTrue(self.c.task['automation_blocked'])

    def test_unresolved_actions_and_matches_are_not_erased(self):
        for field in ('pending','pending_action','deferred_result'):
            container=self.c.runtime.controller.budget.data if field=='pending' else self.c.runtime.controller.data
            container[field]={'id':'uncertain'}
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,'이전 경기'):
                self.c.begin_batch(self.f,30)
            self.assertEqual(container[field],{'id':'uncertain'});container[field]=None

    def test_account_permission_and_missing_capabilities_reject_intent(self):
        self.c.w.cfg['world_arena_validation_accounts']=[]
        with self.assertRaises(ValueError):self.c.request_batch_start()
        self.c.w.cfg['world_arena_validation_accounts']=['account1']
        self.c.adapter.capabilities=[]
        with self.assertRaises(ValueError):self.c.request_batch_start()

    def test_batch_limit_is_integer_and_at_most_thirty(self):
        for limit in (True,0,31,30.0):
            with self.subTest(limit=limit),self.assertRaises(ValueError):self.c.request_batch_start(limit)

    def test_history_is_account_scoped_and_not_calendar_scoped(self):
        self.record('old')
        self.begin();self.record('one');self.record('two','2026-11-04');self.record('other',account='account2')
        self.assertEqual(self.c.budget_summary()['played'],2)

    def test_explicit_resume_preserves_request_id_count_and_limit(self):
        self.begin();batch=dict(self.c.task['batch_request']);self.record('one')
        self.c.task['enabled']=False
        self.c.request_batch_start(10);self.c.begin_batch(self.f,10)
        self.assertEqual(self.c.task['batch_request'],batch)
        self.assertEqual(self.c.runtime.controller.budget.data['completed'],1)
        self.assertEqual(self.c.runtime.controller.budget.data['limit'],30)

    def test_midnight_never_refills_request_budget_or_releases_stop(self):
        self.begin();batch=dict(self.c.task['batch_request']);self.record('one')
        c=self.c.runtime.controller;c.budget.data['completed']=1
        c.budget.data['pending']={'id':'current','before':29}
        self.c.task.update(day='2026-11-03',no_more_matches=True)
        with patch('swmanager.world_arena_live.day',return_value='2026-11-04'):
            self.c.refresh_budget_day(c)
        self.assertEqual(c.budget.data['completed'],1);self.assertEqual(c.budget.data['limit'],30)
        self.assertEqual(c.budget.data['pending']['id'],'current')
        self.assertTrue(self.c.task['no_more_matches']);self.assertEqual(self.c.task['batch_request'],batch)

    def test_resume_must_not_hide_journal_budget_disagreement_at_midnight(self):
        self.begin();self.c.task['day']='2026-11-03';self.record('one')
        with patch('swmanager.world_arena_live.day',return_value='2026-11-04'):
            with self.assertRaisesRegex(ValueError,'history_mismatch'):
                self.c.refresh_budget_day(self.c.runtime.controller)

    def test_thirtieth_settlement_cannot_plan_a_thirty_first_queue(self):
        self.begin();c=self.c.runtime.controller
        for n in range(30):
            c.budget.reserve(str(n),30);c.budget.settle(str(n),29,'victory')
        frame={**self.f,'captured_at':1.,'mode':'ranking','match_id':'31','stage_id':'lobby'}
        self.assertIsNone(c.plan(frame,1.));self.assertIsNone(c.budget.data['pending'])

    def test_reopening_both_account_launcher_cannot_reset_completed_account(self):
        self.begin();batch=dict(self.c.task['batch_request'])
        for n in range(30):self.record('done-'+str(n))
        self.c.runtime.controller.budget.data['completed']=30;self.c.task['enabled']=False
        self.c.request_batch_start(30);self.c.begin_batch(self.f,30)
        self.assertEqual(self.c.task['batch_request'],batch)
        self.assertEqual(self.c.task['phase'],'request_complete')
        self.assertEqual(self.c.runtime.controller.budget.data['completed'],30)
        self.assertFalse(self.c.active);self.assertTrue(self.c.runtime.queue_blocked)

    def test_new_explicit_30_uses_new_cursor_after_prior_completed_request(self):
        self.begin()
        old = self.c.task['batch_request']['id']
        for index in range(30):
            self.record(f'previous-{index}')
        self.c.task.update(enabled=False, no_more_matches=True)
        self.c.request_batch_start(30, new_batch=True)
        self.assertTrue(self.c.task['start_requested']['new_batch'])
        self.c.facts=Mock(return_value=self.f)
        self.c.process_start(object(),1.)
        self.assertNotEqual(self.c.task['batch_request']['id'],old)
        self.assertEqual(self.c.task['request_progress']['played'],0)
        self.assertEqual(self.c.task['batch_request']['limit'],30)
        self.assertTrue(self.c.active)

    def test_new_request_does_not_reset_inflight_match(self):
        self.begin()
        old=self.c.task['batch_request']['id']
        self.c.task.update(enabled=False, no_more_matches=True)
        pending={'id':'inflight','before':30}
        self.c.runtime.controller.budget.data['pending']=pending
        with self.assertRaisesRegex(ValueError,'이전 경기'):
            self.c.begin_batch(self.f,30,new_batch=True)
        self.assertEqual(self.c.task['batch_request']['id'],old)
        self.assertEqual(self.c.runtime.controller.budget.data['pending'],pending)

    def test_worker_processes_batch_intent_through_fresh_local_facts(self):
        self.c.request_batch_start();self.c.facts=Mock(return_value=self.f)
        self.c.process_start(object(),1.)
        self.assertTrue(self.c.active);self.assertNotIn('start_requested',self.c.task)
        self.c.facts.assert_called_once();self.c.fresh_facts.assert_not_called()

    def test_unknown_screen_keeps_intent_and_old_block(self):
        self.c.request_batch_start();self.c.facts=Mock(return_value={'verified':False})
        self.c.process_start(object(),1.)
        self.assertTrue(self.c.task['automation_blocked']);self.assertIn('start_requested',self.c.task)

    def test_stop_cancels_not_yet_admitted_batch(self):
        self.c.request_batch_start();self.c.stop_validation()
        self.assertNotIn('start_requested',self.c.task);self.assertFalse(self.c.active)

    def test_desktop_batch_routes_to_worker_without_legacy_certification(self):
        d=Dashboard.__new__(Dashboard);d.async_call=lambda fn:fn();d.manager=SimpleNamespace(resume_worker=Mock())
        w=SimpleNamespace(world_cycle=self.c,control=nullcontext(),history=[])
        d.start_world_arena_batch(w)
        d.manager.resume_worker.assert_called_once_with(w)
        self.assertIn('start_requested',self.c.task);self.assertTrue(self.c.task['automation_blocked'])

    def test_request_progress_display_uses_total_instead_of_today(self):
        self.begin();self.c.task['request_progress']={'played':12,'wins':7,'losses':5,'draws':0}
        report=account_summary({'id':'account1','state':'world_arena_lobby','world_arena':self.c.task})
        self.assertIn('요청 12/30판',report['progress'])
        self.assertEqual(report['bar'],.4)

    def test_old_enabled_flag_alone_never_authorizes_local_batch(self):
        self.c.task.update(enabled=True,automation_blocked=False,runtime_revision=2)
        self.assertFalse(self.c.active)


if __name__=='__main__':unittest.main()
