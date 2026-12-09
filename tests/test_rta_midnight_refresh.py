"""Midnight refresh is observed; a 30-match request never becomes a daily refill."""
import time,unittest
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
import test_world_arena_batch as fixture

class MidnightRefreshTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture.RequestBatchTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.c=self.fixture.c;self.fixture.begin();self.c.w.cfg['mode']='live'
        self.c.w.account={'serial':'one'};self.c.w.device=SimpleNamespace(last_capture_at=time.monotonic())

    def test_refresh_invalidates_cached_wings_and_keeps_request_id_counter_and_pending(self):
        c=self.c;c.task['day']='2026-11-03';request=c.task['batch_request']['id']
        c.runtime.controller.budget.reserve('match',12);c.task['remaining']=12
        with patch('swmanager.world_arena_live.day',return_value='2026-11-04'):c.refresh_budget_day(c.runtime.controller)
        self.assertIsNone(c.task['remaining']);self.assertTrue(c.task['wing_reset_pending'])
        self.assertEqual(c.task['batch_request']['id'],request)
        self.assertEqual(c.runtime.controller.budget.data['pending']['queued_day'],'2026-11-03')
        self.assertEqual(c.runtime.controller.budget.data['completed'],0)

    def test_result_crossing_midnight_preserves_real_wing_jump_and_counts_once(self):
        c=self.c;c.task['day']='2026-11-03';c.runtime.controller.budget.reserve('match',12)
        c.runtime.controller.data['deferred_result']={'match_id':'match','result':'victory'}
        c.runtime.step=Mock(return_value=None);c.reload_validation_adapter=Mock()
        c.w.operation=None;c.w.store=Mock();c.w.store.unresolved.return_value=[]
        c.adapter.metrics={};c.evidence_futures=[];c.evidence_number=0;c.last_evidence_stage=('match','lobby','lobby')
        c.facts=Mock(return_value={'account':'account1','match_id':'match','stage':'lobby','stage_id':'lobby','verified':True,'wings':30})
        with patch('swmanager.world_arena_live.day',return_value='2026-11-04'):c.tick(None,time.monotonic())
        self.assertEqual(c.budget_summary()['played'],1)
        self.assertEqual(c.runtime.controller.budget.data['completed'],1)
        self.assertIsNone(c.runtime.controller.budget.data['pending'])
        row=c.journal.db.execute('select before_wings,after_wings,source from rta_matches').fetchone()
        self.assertEqual(row,(12,30,'verified_result_after_daily_reset'))

    def test_clock_change_without_new_counter_evidence_cannot_settle(self):
        c=self.c;c.runtime.controller.budget.reserve('match',12)
        with self.assertRaises(ValueError):c.runtime.controller.budget.settle('match',30,'victory')
        c.runtime.controller.budget.data['pending']['queued_day']='2026-11-04'
        with self.assertRaises(ValueError):c.runtime.controller.budget.settle('match',30,'victory','2026-11-04','2026-11-04')
        self.assertEqual(c.runtime.controller.budget.data['completed'],0)

    def test_restart_recovers_old_queue_day_only_from_matching_local_queue_evidence(self):
        c=self.c;identity='a'*32;c.runtime.controller.budget.reserve(identity,26)
        c.w.cfg['data_dir']=self.fixture.tmp.name
        folder=Path(self.fixture.tmp.name)/'world-arena-evidence'/identity;folder.mkdir(parents=True)
        evidence={'account':'account2','stage':'lobby','action':{'kind':'queue'},'at':1793717729}
        (folder/'0001.json').write_text(json.dumps(evidence),encoding='utf8');c.restore_queued_day()
        self.assertNotIn('queued_day',c.runtime.controller.budget.data['pending'])
        evidence['account']='account1';(folder/'0002.json').write_text(json.dumps(evidence),encoding='utf8')
        c.restore_queued_day();self.assertEqual(c.runtime.controller.budget.data['pending']['queued_day'],'2026-11-03')

    def test_start_reconciles_finished_midnight_match_before_admitting_another(self):
        c=self.c;identity='a'*32;c.runtime.controller.budget.reserve(identity,26)
        c.runtime.controller.budget.data['pending']['queued_day']='2026-11-03'
        c.runtime.controller.data['deferred_result']={'match_id':identity,'result':'defeat'}
        c.runtime.controller.data['pending_action']={'kind':'close_result','value':None,'token':identity+':result:close'}
        c.task.update(no_more_matches=True,input_fault='screen_facts_unverified');c.request_batch_start()
        c.facts=Mock(return_value={'account':'account1','verified':True,'stage':'lobby','wings':30})
        with patch('swmanager.world_arena_live.day',return_value='2026-11-04'):self.assertTrue(c.process_start(None,1))
        self.assertIsNone(c.runtime.controller.budget.data['pending'])
        self.assertIsNone(c.runtime.controller.data['pending_action'])
        self.assertEqual(c.budget_summary()['played'],1);self.assertEqual(c.budget_summary()['losses'],1)
        self.assertIn('start_requested',c.task)
        c.runtime.dispatch.assert_not_called()

    def preflight(self,stopped=False):
        c=self.c;c.task.update(enabled=False,no_more_matches=True,phase='request_waiting_wings',waiting_wings_day='2026-11-03',remaining=0)
        c.preflight_vision=Mock();c.preflight_vision.facts.return_value={'stage':'lobby','wings':30}
        c.w.store=Mock();c.w.store.flag.return_value={};c.stopped.return_value=stopped
        c.facts=Mock(return_value={'account':'account1','verified':True,'stage':'lobby','wings':30})
        with patch('swmanager.world_arena_live.day',return_value='2026-11-04'):c.observe_preflight(None)
        return c

    def test_verified_next_day_refill_resumes_only_existing_remaining_request(self):
        request=self.c.task['batch_request']['id'];c=self.preflight()
        self.assertTrue(c.active);self.assertEqual(c.task['batch_request']['id'],request)
        self.assertEqual(c.task['batch_request']['limit'],30)
        self.assertEqual(c.task['wing_observation']['remaining'],30)

    def test_user_stop_is_never_cleared_by_midnight(self):
        c=self.preflight(stopped=True);self.assertFalse(c.active)
        self.assertEqual(c.task['phase'],'request_waiting_wings')

if __name__=='__main__':unittest.main()
