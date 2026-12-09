"""All-account World Arena controls share the existing guarded batch API."""
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_world_arena_batch as fixture
from swmanager.channel_menu import actions
from swmanager.dashboard import Dashboard
from swmanager.remote import RemoteCommands
from swmanager.world_arena import Controller
from swmanager.world_arena_controls import start_all,summary
from swmanager.world_arena_live import day
from swmanager.world_arena_runtime import LocalRunner


class AllWorldArena(unittest.TestCase):
    def setUp(self):
        self.cfg={'input_backend':'mumu_direct','world_arena_validation_accounts':['account1','account2','account3']}
        self.fixtures=[];workers=[]
        for n,name in enumerate(('다에','옥절','희옥'),1):
            f=fixture.RequestBatchTests();f.setUp();self.addCleanup(f.doCleanups);self.fixtures.append(f)
            w=f.c.w;w.id=f'account{n}';w.cfg=self.cfg;w.name=f'{n}번 계정';w.account={'summoner_name':name}
            w.control=threading.RLock();w.paused=threading.Event();w.stop=threading.Event()
            w.store=SimpleNamespace(unresolved=Mock(return_value=[]));w.operation=None
            w.world_cycle=f.c;workers.append(w)
            f.c.runtime=LocalRunner(Controller(w.id,list('abcdefghij'),planner=object()),Mock(return_value=True),Mock(),Mock(return_value=True))
        self.m=SimpleNamespace(cfg=self.cfg,workers=workers,emergency=threading.Event(),resume_worker=Mock())
        self.c=RemoteCommands(self.m,Path(self.fixtures[0].tmp.name)/'remote.sqlite3');self.addCleanup(self.c.db.close)

    def body(self,reply):return reply['template']['outputs'][0]['textCard']['description']

    def dashboard(self):
        d=Dashboard.__new__(Dashboard);d.manager=self.m;d.busy=set();d.errors=[]
        d.arena_batch_message='';d.async_call=lambda fn:fn()
        return d

    def test_home_shows_world_button_without_starting_anything(self):
        reply=self.c.handle('owner','메뉴')
        by_label={b['label']:b['messageText'] for b in actions(reply)}
        self.assertEqual(by_label['전체 월드아레나'],'전체 월드아레나 시작')
        self.assertIn('전체 일반아레나',by_label);self.assertIn('전체 차원아레나',by_label)
        self.assertEqual(len(reply['template']['outputs'][0]['textCard']['buttons']),3)
        self.assertNotIn('전체 챌린지 시작',by_label)   # 2026-12-09 v1.2.0: challenge removed
        self.assertLessEqual(len(reply['template']['outputs']),3)
        for output in reply['template']['outputs']:
            self.assertLessEqual(len(output['textCard']['buttons']),3)
        for f in self.fixtures:f.c.save.assert_not_called();f.c.fresh_facts.assert_not_called()
        self.m.resume_worker.assert_not_called()

    def test_kakao_admits_all_accounts_and_preserves_budgets(self):
        budgets=[]
        for f in self.fixtures:
            data=f.c.runtime.controller.budget.data
            data.update(completed=7,pending={'id':'live-match','before':23});budgets.append(dict(data))
        reply=self.c.handle('owner','전체 월드아레나 시작')
        self.assertIn('새 접수 3',self.body(reply))
        for name in ('다에','옥절','희옥'):self.assertIn(name+' · 접수',self.body(reply))
        self.assertEqual(self.m.resume_worker.call_count,3)
        for f,before in zip(self.fixtures,budgets):
            self.assertEqual(f.c.task['start_requested']['batch'],30)
            self.assertTrue(f.c.task['start_requested']['until_empty'])
            self.assertEqual(f.c.runtime.controller.budget.data,before)
            f.c.fresh_facts.assert_not_called()
        self.assertIn('접수는 완료가 아닙니다',self.body(reply))
        self.assertEqual(self.c.db.execute('SELECT count(*) FROM commands').fetchone(),(0,))

    def test_gui_and_kakao_duplicates_preserve_same_intents(self):
        self.c.handle('owner','전체 월드아레나 시작')
        intents=[f.c.task['start_requested'] for f in self.fixtures]
        saves=[f.c.save.call_count for f in self.fixtures]
        ui=self.dashboard();ui.start_all_arena('world_arena')
        self.assertIn('새 접수 0 · 기존 요청 3',ui.arena_batch_message)
        for alias in ('모두 월드아레나 실행','전체 실레나 시작','모든 계정 월드 아레나 30판 시작','전체 월레나'):
            self.assertIn('기존 요청 3',self.body(self.c.handle('owner',alias)))
        for f,intent,count in zip(self.fixtures,intents,saves):
            self.assertIs(f.c.task['start_requested'],intent);self.assertEqual(f.c.save.call_count,count)
        self.assertEqual(self.m.resume_worker.call_count,3)
        self.assertFalse(ui.busy)

    def test_active_matches_are_not_restarted(self):
        for f in self.fixtures:
            w=f.c.w
            f.c.task.update(enabled=True,automation_blocked=False,live_verified=True,runtime_revision=2,
                batch_request={'id':'active-'+w.id,'account':w.id,'limit':30,'after_rowid':0,'until_empty':True},
                batch_execution='active-'+w.id)
            f.c.task.pop('input_fault',None)
            f.c.runtime.controller.budget.data['pending']={'id':'current-game','before':20}
        result=start_all(self.m)
        self.assertTrue(all(row['state']=='existing' for row in result))
        self.m.resume_worker.assert_not_called()
        for f in self.fixtures:
            self.assertNotIn('start_requested',f.c.task)
            self.assertEqual(f.c.runtime.controller.budget.data['pending']['id'],'current-game')

    def test_exhausted_account_does_not_block_others(self):
        self.fixtures[1].c.task['wing_observation']={'day':day(),'remaining':0}
        reply=self.c.handle('owner','전체 월드아레나 시작')
        self.assertIn('새 접수 2 · 기존 요청 0 · 접수 불가 1',self.body(reply))
        self.assertIn('옥절 · 접수 불가\n오늘 월드아레나 날개',self.body(reply))
        self.assertNotIn('start_requested',self.fixtures[1].c.task)
        self.assertIn('start_requested',self.fixtures[2].c.task)

    def test_missing_profile_and_permissions_remain_per_account(self):
        self.m.workers[1].world_cycle=None
        self.cfg['world_arena_validation_accounts']=['account1','account2']
        rows=start_all(self.m)
        self.assertEqual([r['state'] for r in rows],['accepted','blocked','blocked'])
        self.assertIn('프로필',rows[1]['detail']);self.assertIn('허용 계정',rows[2]['detail'])

    def test_emergency_never_releases_or_enqueues_any_account(self):
        self.m.emergency.set()
        self.assertTrue(all(r['state']=='blocked' for r in start_all(self.m)))
        self.assertTrue(self.m.emergency.is_set());self.m.resume_worker.assert_not_called()
        for f in self.fixtures:self.assertNotIn('start_requested',f.c.task)

    def test_unresolved_transaction_is_not_admitted(self):
        self.m.workers[1].store.unresolved.return_value=[('purchase-id','purchase')]
        rows=start_all(self.m)
        self.assertEqual([r['state'] for r in rows],['accepted','blocked','accepted'])
        self.assertNotIn('start_requested',self.fixtures[1].c.task)

    def test_failed_resume_removes_only_new_unstarted_intent(self):
        def resume(w):
            if w.id=='account2':raise ValueError('관리 재개 실패')
        self.m.resume_worker.side_effect=resume
        rows=start_all(self.m)
        self.assertEqual([r['state'] for r in rows],['accepted','blocked','accepted'])
        self.assertNotIn('start_requested',self.fixtures[1].c.task)

    def test_pending_request_still_requires_local_engine(self):
        self.c.handle('owner','전체 월드아레나 시작')
        self.fixtures[1].c.adapter=None
        rows=start_all(self.m)
        self.assertEqual([r['state'] for r in rows],['existing','blocked','existing'])
        self.assertIn('로컬 밴픽',rows[1]['detail'])

    def test_gui_works_without_kakao_server(self):
        self.m.skill_server=None
        ui=self.dashboard();ui.start_all_arena('world_arena')
        self.assertIn('새 접수 3',ui.arena_batch_message)
        for name in ('다에','옥절','희옥'):self.assertIn(name,ui.arena_batch_message)

    def test_gui_debounces_while_request_job_is_pending(self):
        ui=self.dashboard();jobs=[];ui.async_call=jobs.append
        ui.start_all_arena('world_arena');ui.start_all_arena('world_arena')
        self.assertEqual(len(jobs),1)
        jobs[0]();self.assertFalse(ui.busy)

    def test_empty_and_name_fallback(self):
        self.m.workers[0].account={}
        self.assertEqual(start_all(self.m)[0]['name'],'1번 계정')
        self.m.workers=[]
        self.assertEqual(summary(start_all(self.m)),'연결된 계정이 없습니다.')
        ui=self.dashboard();ui.start_all_arena('world_arena')
        self.assertIn('연결된 계정이 없습니다',ui.arena_batch_message)

    def test_individual_kakao_request_is_preserved(self):
        self.c.handle('owner','2번 월드아레나 30판 시작')
        self.assertIn('start_requested',self.fixtures[1].c.task)
        self.assertNotIn('start_requested',self.fixtures[0].c.task)
        self.assertNotIn('start_requested',self.fixtures[2].c.task)


if __name__=='__main__':unittest.main()
