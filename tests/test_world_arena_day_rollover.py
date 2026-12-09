import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swmanager.store import Store
from swmanager.world_arena import MatchJournal
from swmanager.world_arena_live import WorldCycle


YESTERDAY='2026-10-31'
TODAY='2026-11-01'


class DayRolloverTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.root=Path(self.directory.name)
        self.store=Store(self.root/'ledger.sqlite3')
        self.journal=MatchJournal(self.root/'world-arena.sqlite3')
        self.cycles=[]

    def tearDown(self):
        for cycle in self.cycles:cycle.journal.db.close()
        self.journal.db.close()
        self.store.db.close()
        self.directory.cleanup()

    def record(self,account,date,count):
        for i in range(count):
            self.journal.record(f'{account}-{date}-{i}',account,date,'victory',30-i,29-i)

    def task(self,account,date,completed):
        return {'day':date,'enabled':True,'live_verified':True,'runtime_revision':2,
                'run_daily':True,'remaining':30-completed,
                'controller':{'account':account,'budget':{'account':account,'limit':30,
                    'completed':completed,'pending':None,'results':['previous-match']},
                    'pending_action':None,'acked':['previous-match:queue'],
                    'selection':{'token':'previous-match:turn','slot':1}}}

    def cycle(self,account,task,today=TODAY):
        profile=self.root/f'{account}.json'
        profile.write_text(json.dumps({'account':account,'favorites':list('abcdefghij'),
                                       'catalog':'unused.json'}),encoding='utf-8')
        self.store.flag(account,'world_arena_task',task)
        worker=SimpleNamespace(id=account,store=self.store,
            cfg={'data_dir':str(self.root),'_config_path':str(self.root/'config.json'),
                 'world_arena_validation_accounts':['account1','account3']},
            account={'world_arena_profile':profile.name},
            rec=SimpleNamespace(path=self.root/'profiles'/'account.json',energy_bank={}),
            paused=threading.Event(),emergency=threading.Event(),stop=threading.Event(),
            device=SimpleNamespace(capture=Mock(side_effect=AssertionError('unexpected capture'))))
        adapter=SimpleNamespace(capabilities=WorldCycle.REQUIRED_FACTS,offline_verified=True)
        cycle=object.__new__(WorldCycle)
        self.cycles.append(cycle)
        with patch('swmanager.world_arena_live.day',return_value=today), \
             patch('swmanager.world_arena_live.WorldVision'), \
             patch('swmanager.skill_catalog.SkillPlanner.load',return_value=object()), \
             patch('swmanager.world_arena_adapter.WorldScreenAdapter',return_value=adapter):
            WorldCycle.__init__(cycle,worker)
        return cycle

    def test_restart_uses_today_history_for_each_account_and_keeps_matching_stopped(self):
        for account,count in (('account1',3),('account3',2)):
            with self.subTest(account=account):
                self.record(account,YESTERDAY,count)
                self.record(account,TODAY,1)
                cycle=self.cycle(account,self.task(account,YESTERDAY,count))
                self.assertEqual(cycle.runtime.controller.budget.data,
                    {'account':account,'limit':30,'completed':1,'pending':None,'results':[]})
                self.assertEqual(cycle.task['day'],TODAY)
                self.assertEqual(cycle.task['summary']['played'],1)
                self.assertIsNone(cycle.task['remaining'])
                self.assertFalse(cycle.active)
                self.assertFalse(cycle.task['run_daily'])
                self.assertEqual(cycle.runtime.controller.data['acked'],[])
                self.assertIsNone(cycle.runtime.controller.data['selection'])
                self.assertEqual(self.journal.summary(YESTERDAY,account)['played'],count)
                saved=self.store.flag(account,'world_arena_task')
                self.assertEqual(saved['controller']['budget']['completed'],1)
                cycle.w.device.capture.assert_not_called()

    def test_second_restart_keeps_same_day_budget_and_limit(self):
        self.record('account1',YESTERDAY,3)
        first=self.cycle('account1',self.task('account1',YESTERDAY,3))
        first.runtime.controller.budget.data['limit']=1
        first.save()
        second=self.cycle('account1',self.store.flag('account1','world_arena_task'))
        self.assertEqual(second.runtime.controller.budget.data['completed'],0)
        self.assertEqual(second.runtime.controller.budget.data['limit'],1)

    def test_same_day_history_mismatch_still_rejected(self):
        with self.assertRaisesRegex(ValueError,'world_arena_budget_history_mismatch'):
            self.cycle('account1',self.task('account1',TODAY,1))

    def test_rollover_does_not_hide_a_previous_day_history_mismatch(self):
        with self.assertRaisesRegex(ValueError,'world_arena_budget_history_mismatch'):
            self.cycle('account1',self.task('account1',YESTERDAY,1))

    def test_old_unresolved_match_input_or_result_is_preserved_and_cannot_queue(self):
        self.record('account1',YESTERDAY,1)
        for field,value in (('pending',{'id':'unfinished','before':29}),
                            ('pending_action',{'kind':'target','value':'enemy','token':'unfinished:turn:target'}),
                            ('deferred_result',{'match_id':'unfinished','result':'victory'})):
            with self.subTest(field=field):
                task=self.task('account1',YESTERDAY,1)
                state=task['controller']['budget'] if field=='pending' else task['controller']
                state[field]=value
                original=copy.deepcopy(task['controller'])
                cycle=self.cycle('account1',task)
                self.assertEqual(cycle.runtime.controller.budget.data['completed'],1)
                self.assertEqual(cycle.task['day'],YESTERDAY)
                self.assertEqual(cycle.task['phase'],'halted')
                self.assertFalse(cycle.active)
                for key,val in original.items():self.assertEqual(cycle.runtime.controller.data[key],val)
                with patch('swmanager.world_arena_live.day',return_value=TODAY):
                    with self.assertRaisesRegex(ValueError,'이전 경기 또는 입력 결과'):
                        cycle.request_validation()
                cycle.w.device.capture.assert_not_called()

    def test_explicit_start_after_midnight_uses_today_count_and_one_match_limit(self):
        self.record('account1',YESTERDAY,2)
        self.record('account1',TODAY,3)
        cycle=self.cycle('account1',self.task('account1',YESTERDAY,2),today=YESTERDAY)
        cycle.fresh_facts=Mock(return_value={'verified':True,'stage':'lobby'})
        with patch('swmanager.world_arena_live.day',return_value=TODAY):
            cycle.request_validation()
        self.assertEqual(cycle.runtime.controller.budget.data['completed'],3)
        self.assertEqual(cycle.runtime.controller.budget.data['limit'],4)
        self.assertEqual(cycle.task['day'],TODAY)
        self.assertTrue(cycle.task['enabled'])
        self.assertFalse(cycle.runtime.queue_blocked)
        self.assertFalse(cycle.task['run_daily'])
        cycle.fresh_facts.assert_called_once()
        cycle.w.device.capture.assert_not_called()

    def test_old_task_without_controller_initializes_from_recorded_day(self):
        self.record('account1',YESTERDAY,2)
        cycle=self.cycle('account1',{'day':YESTERDAY})
        self.assertEqual(cycle.task['day'],TODAY)
        self.assertEqual(cycle.runtime.controller.budget.data['completed'],0)


if __name__=='__main__':unittest.main()
