"""Batch normal arena admissions use the existing authenticated command queue."""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_remote_and_images as fixture
from swmanager.channel_menu import actions
from swmanager.dashboard import Dashboard


class AllArenaTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.RemoteTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c=self.f.commands;self.m=self.f.m
        for n in (2,3):
            worker,_,_=self.f.f.worker(f'account{n}')
            worker.name=f'{n}번 계정';self.m.workers.append(worker)
        for worker,name in zip(self.m.workers,('다에','옥절','희옥')):
            worker.account['summoner_name']=name

    def rows(self):
        return self.c.db.execute('SELECT account,action,status FROM commands ORDER BY account').fetchall()

    def body(self,reply):
        return reply['template']['outputs'][0]['textCard']['description']

    def test_home_has_one_tap_batch_and_remains_read_only(self):
        root=self.c.handle('owner','홈')
        buttons={b['label']:b['messageText'] for b in actions(root)}
        self.assertEqual(buttons['전체 일반아레나'],'전체 일반아레나 시작')
        self.assertEqual(buttons['전체 차원아레나'],'전체 차원아레나 시작')
        self.assertEqual([b['messageText'] for b in actions(root)[:3]],
                         [f'{n}번 현황' for n in (1,2,3)])
        for n in (1,2,3):
            self.assertIn(f'{n}번 날개소모',[b['messageText'] for b in actions(self.c.handle('owner',f'{n}번 전투 메뉴'))])
        self.assertEqual(self.rows(),[])
        self.assertEqual(self.f.f.adb.taps,[])

    def test_batch_admits_only_normal_arena_for_all_three_with_names(self):
        reply=self.c.handle('owner','전체 일반아레나 시작')
        self.assertEqual(self.rows(),[(f'account{n}','arena','queued') for n in (1,2,3)])
        body=self.body(reply)
        self.assertIn('새 접수 3',body)
        for name in ('다에','옥절','희옥'):self.assertIn(name+' · 접수',body)
        self.assertIn('접수는 완료가 아닙니다',body)
        self.assertEqual(self.f.f.adb.taps,[])

    def test_individual_and_batch_retries_share_duplicate_prevention(self):
        self.c.handle('owner','2번 날개소모')
        reply=self.c.handle('owner','전체 아레나')
        self.assertIn('새 접수 2 · 기존 요청 1',self.body(reply))
        self.assertIn('옥절 · 기존 요청 유지',self.body(reply))
        self.c.db.execute("UPDATE commands SET status='running' WHERE account='account1'")
        self.c.db.execute("UPDATE commands SET status='succeeded' WHERE account='account3'")
        for alias in ('모두 아레나 실행','전체 날개소모','전체 일반 아레나 시작','모든 계정 일반아레나'):
            self.assertIn('새 접수 0 · 기존 요청 3',self.body(self.c.handle('owner',alias)))
        self.assertEqual(len(self.rows()),3)

    def test_uncertain_purchase_blocks_one_account_only(self):
        self.c.db.execute("INSERT INTO commands VALUES('purchase','owner','account2','purchase',?,'uncertain','')",(time.time()-86400,))
        body=self.body(self.c.handle('owner','전체 일반아레나 시작'))
        self.assertIn('새 접수 2 · 기존 요청 0 · 접수 불가 1',body)
        self.assertIn('옥절 · 접수 불가\n해당 계정에 처리 중',body)
        self.assertEqual(self.rows(),[('account1','arena','queued'),('account2','purchase','uncertain'),('account3','arena','queued')])

    def test_switching_cancels_queued_activity_only_for_each_target(self):
        self.c.handle('owner','1번 용던 변경')
        self.c.handle('owner','전체 일반아레나 시작')
        self.assertEqual(self.c.db.execute("SELECT status FROM commands WHERE action LIKE 'dungeon:%'").fetchone(),('cancelled',))
        self.assertEqual(self.c.db.execute("SELECT count(*) FROM commands WHERE action='arena' AND status='queued'").fetchone(),(3,))

    def test_emergency_never_resumes_or_queues_any_account(self):
        self.m.emergency.set()
        body=self.body(self.c.handle('owner','전체 일반아레나 시작'))
        self.assertIn('접수 불가 3',body)
        self.assertEqual(self.rows(),[])
        self.assertTrue(self.m.emergency.is_set())

    def test_no_connected_accounts(self):
        self.m.workers=[]
        self.assertEqual(self.body(self.c.handle('owner','전체 일반아레나 시작')),'연결된 계정이 없습니다.')
        self.assertEqual(self.rows(),[])

    def test_execution_failure_does_not_prevent_other_accounts_and_results_use_names(self):
        self.c.handle('owner','전체 일반아레나 시작')
        for worker in self.m.workers:
            worker.start_remote=Mock(side_effect=lambda cid,action,done:done(cid,'succeeded','완료'))
        self.m.workers[1].start_remote.side_effect=ValueError('관찰 전용 계정')
        with patch.object(self.c.stop,'wait',side_effect=[False,True]):self.c.run()
        self.assertEqual(self.rows(),[('account1','arena','succeeded'),('account2','arena','failed'),('account3','arena','succeeded')])
        for worker in self.m.workers:
            self.assertEqual(worker.start_remote.call_args.args[1],'arena')
        body=self.body(self.c.handle('owner','결과 조회'))
        for name in ('다에','옥절','희옥'):self.assertIn(name+' · 아레나 날개 소모',body)
        self.assertIn('실패\n관찰 전용 계정',body)
        self.assertEqual(self.f.f.adb.taps,[])

    def test_batch_does_not_alias_invalid_account_or_malformed_command(self):
        for text in ('전체 아레나 구매','전체 차원아레나 구매','4번 날개소모'):
            with self.assertRaises(ValueError):self.c.handle('owner',text)
        self.assertEqual(self.rows(),[])

    def test_dimension_batch_is_separate_and_deduplicates_individual_requests(self):
        self.c.handle('owner','2번 차원아레나')
        reply=self.c.handle('owner','전체 차원아레나 시작')
        self.assertEqual(self.rows(),[(f'account{n}','dimension_arena','queued') for n in (1,2,3)])
        self.assertIn('새 접수 2 · 기존 요청 1',self.body(reply))
        for alias in ('전체 차원 아레나 날개소모','모든 계정 차원아레나 실행','모두 차원아레나'):
            self.assertIn('새 접수 0 · 기존 요청 3',self.body(self.c.handle('owner',alias)))
        self.assertEqual(len(self.rows()),3)

    def test_switching_between_batch_types_keeps_only_latest_queued_activity(self):
        for text,expected in [('전체 차원아레나 시작','dimension_arena'),('전체 일반아레나 시작','arena'),
                              ('전체 차원아레나 시작','dimension_arena')]:
            self.c.handle('owner',text)
            self.assertEqual(self.c.db.execute("SELECT account,action FROM commands WHERE status='queued' ORDER BY account").fetchall(),
                             [(f'account{n}',expected) for n in (1,2,3)])

    def dashboard(self,connected):
        ui=Dashboard.__new__(Dashboard)
        ui.manager=self.m;ui.busy=set();ui.errors=[];ui.local_arena_pending=set();ui.arena_batch_message=''
        ui.async_call=lambda fn:fn()
        self.m.skill_server=SimpleNamespace(commands=self.c) if connected else None
        return ui

    def test_dashboard_buttons_share_remote_admission_for_both_arena_types(self):
        ui=self.dashboard(True)
        for action in ('arena','dimension_arena'):
            ui.start_all_arena(action);ui.start_all_arena(action)
            self.assertEqual(self.c.db.execute("SELECT account,action FROM commands WHERE status='queued' ORDER BY account").fetchall(),
                             [(f'account{n}',action) for n in (1,2,3)])
            self.assertIn('기존 요청 3',ui.arena_batch_message)
            for name in ('다에','옥절','희옥'):self.assertIn(name,ui.arena_batch_message)
        self.assertFalse(ui.busy)
        self.assertEqual(self.f.f.adb.taps,[])

    def test_kakao_and_dashboard_share_duplicate_prevention_across_sources(self):
        ui=self.dashboard(True)
        for text,action in [('전체 일반아레나 시작','arena'),('전체 차원아레나 시작','dimension_arena')]:
            self.c.handle('owner',text)
            ui.start_all_arena(action)
            self.assertIn('새 접수 0 · 기존 요청 3',ui.arena_batch_message)
            self.assertEqual(self.c.db.execute("SELECT count(*) FROM commands WHERE action=? AND status='queued'",(action,)).fetchone(),(3,))

    def test_dashboard_works_without_kakao_and_deduplicates_each_account(self):
        ui=self.dashboard(False)
        for worker in self.m.workers:
            worker.start_remote=Mock();worker.arena_cycle.phase=''
        self.m.workers[1].start_remote.side_effect=ValueError('관찰 전용 계정')
        for action in ('arena','dimension_arena'):
            ui.start_all_arena(action)
            self.assertIn('옥절 · 접수 불가 · 관찰 전용 계정',ui.arena_batch_message)
            self.assertIn('희옥 · 접수',ui.arena_batch_message)
            ui.start_all_arena(action)
            self.assertIn('다에 · 기존 요청 유지',ui.arena_batch_message)
            self.assertIn('희옥 · 기존 요청 유지',ui.arena_batch_message)
        for worker in (self.m.workers[0],self.m.workers[2]):
            self.assertEqual([call.args[1] for call in worker.start_remote.call_args_list],['arena','dimension_arena'])
            for call in worker.start_remote.call_args_list:call.args[2](call.args[0],'succeeded',worker.id+' 완료')
            self.assertEqual(worker.history[-1][1],worker.id+' 완료')
        self.assertFalse(ui.local_arena_pending)

    def test_dashboard_emergency_and_empty_accounts_keep_clear_results(self):
        ui=self.dashboard(True);self.m.emergency.set()
        ui.start_all_arena('dimension_arena')
        self.assertIn('접수 불가 3',ui.arena_batch_message)
        self.assertEqual(self.rows(),[])
        self.m.workers=[]
        for connected in (True,False):
            ui=self.dashboard(connected);ui.start_all_arena('arena')
            self.assertIn('연결된 계정이 없습니다',ui.arena_batch_message)


if __name__=='__main__':unittest.main()
