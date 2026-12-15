"""2026-12-15 user: "일괄 시탑노말 시탑하드도 기능만들어줘요" (design 08).

전체 시험의탑 노말/하드/중지: 관리자 일괄 카드와 카톡이 계정별 시험의탑 요청과 같은 접수 규칙을 쓴다.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_remote_and_images as fixture
from swmanager.channel_menu import actions
from swmanager.dashboard import Dashboard


class TowerBatchTests(unittest.TestCase):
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

    def test_batch_normal_and_hard_queue_the_account_tower_request_for_all(self):
        for text,action in [('전체 시험의탑 노말 시작','tower:normal'),('전체 시탑 하드','tower:hard')]:
            body=self.body(self.c.handle('owner',text))
            # the newer activity request replaces the queued one (same rule as the account buttons)
            self.assertEqual(self.c.db.execute("SELECT account,action FROM commands WHERE status='queued' ORDER BY account").fetchall(),
                             [(f'account{n}',action) for n in (1,2,3)])
            self.assertIn('새 접수 3',body)
            for name in ('다에','옥절','희옥'):self.assertIn(name+' · 접수',body)
            self.assertIn('100층까지',body)
        self.assertEqual(self.f.f.adb.taps,[])

    def test_aliases_and_duplicates(self):
        self.c.handle('owner','2번 시탑 노말 시작')
        self.assertIn('새 접수 2 · 기존 요청 1',self.body(self.c.handle('owner','모두 시탑 노말')))
        for alias in ('일괄 시탑 노말 시작','모든 계정 시험의 탑 노말 진행','전체 시험의탑 노말'):
            self.assertIn('새 접수 0 · 기존 요청 3',self.body(self.c.handle('owner',alias)))
        self.assertEqual(len(self.rows()),3)
        for text in ('전체 시탑','전체 시탑 지옥 시작','4번 시탑 노말'):
            with self.assertRaises(ValueError):self.c.handle('owner',text)

    def test_queued_rows_run_as_account_tower_requests(self):
        self.c.handle('owner','전체 시험의탑 하드 시작')
        for worker in self.m.workers:
            worker.start_remote=Mock(side_effect=lambda cid,action,done:done(cid,'succeeded','완료'))
        with patch.object(self.c.stop,'wait',side_effect=[False,True]):self.c.run()
        self.assertEqual(self.rows(),[(f'account{n}','tower:hard','succeeded') for n in (1,2,3)])
        for worker in self.m.workers:self.assertEqual(worker.start_remote.call_args.args[1],'tower:hard')

    def test_batch_stop_only_reaches_accounts_on_the_tower(self):
        # tower:stop is a settle-and-pause in the engine: an account in a dungeon must not be stopped
        for w in self.m.workers:self.assertFalse(w.tower_cycle.active)
        self.m.workers[1].tower_cycle.task['enabled']=True
        body=self.body(self.c.handle('owner','전체 시험의탑 중지'))
        self.assertEqual(self.rows(),[('account2','tower:stop','queued')])
        self.assertIn('다에 · 시험의탑 진행 중 아님',body)
        self.assertIn('옥절 · 접수',body)

    def test_emergency_refuses_all(self):
        self.m.emergency.set()
        self.assertIn('접수 불가 3',self.body(self.c.handle('owner','전체 시험의탑 노말 시작')))
        self.assertEqual(self.rows(),[])

    def test_kakao_tower_menu_offers_batch_buttons(self):
        reply=self.c.handle('owner','시험의탑 메뉴')
        texts=[b['messageText'] for b in actions(reply)]+[q['messageText'] for q in reply['template'].get('quickReplies',[])]
        for t in ('전체 시험의탑 노말 시작','전체 시험의탑 하드 시작','전체 시험의탑 중지'):self.assertIn(t,texts)
        self.assertEqual(self.rows(),[])

    def dashboard(self,connected):
        ui=Dashboard.__new__(Dashboard)
        ui.manager=self.m;ui.busy=set();ui.errors=[];ui.local_arena_pending=set();ui.arena_batch_message=''
        ui.async_call=lambda fn:fn()
        self.m.skill_server=SimpleNamespace(commands=self.c) if connected else None
        return ui

    def test_dashboard_buttons_share_kakao_admission(self):
        ui=self.dashboard(True)
        ui.start_all_tower('normal')
        self.assertEqual(self.c.db.execute("SELECT account,action FROM commands WHERE status='queued' ORDER BY account").fetchall(),
                         [(f'account{n}','tower:normal') for n in (1,2,3)])
        self.assertTrue(ui.arena_batch_message.startswith('전체 시험의탑 노말'))
        for name in ('다에','옥절','희옥'):self.assertIn(name,ui.arena_batch_message)
        ui.start_all_tower('hard')
        self.assertEqual(self.c.db.execute("SELECT count(*) FROM commands WHERE action='tower:hard' AND status='queued'").fetchone(),(3,))
        self.assertFalse(ui.busy)
        with self.assertRaises(ValueError):ui.start_all_tower('hell')

    def test_dashboard_without_kakao_calls_each_worker(self):
        ui=self.dashboard(False)
        for worker in self.m.workers:worker.start_remote=Mock()
        self.m.workers[1].start_remote.side_effect=ValueError('처리 중인 작업')
        ui.start_all_tower('hard')
        self.assertIn('옥절 · 접수 불가 · 처리 중인 작업',ui.arena_batch_message)
        self.assertIn('희옥 · 접수',ui.arena_batch_message)
        for worker in self.m.workers:self.assertEqual(worker.start_remote.call_args.args[1],'tower:hard')
        ui.start_all_tower('stop')
        self.assertIn('시험의탑 진행 중 아님',ui.arena_batch_message)
        self.assertEqual(self.m.workers[0].start_remote.call_count,1)


if __name__=='__main__':unittest.main()
