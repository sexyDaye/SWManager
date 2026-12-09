import unittest
from types import SimpleNamespace
from datetime import datetime
from zoneinfo import ZoneInfo
from swmanager.reports import account_summary,format_report
from swmanager.channel_menu import home,actions
from swmanager.app import Manager

NOW=2000000000

class MobilePresentationTests(unittest.TestCase):
    def status(self,**extra):
        return dict(dict(id='account1',name='1번 계정',state='running',paused=False,dungeon='dragon',last_seen=NOW,
            progress={'count':11,'total':30,'updated':NOW},energy=273,energy_updated=NOW,wings=10,wings_updated=NOW),**extra)

    def test_fresh_progress_and_stale_values_are_distinct(self):
        c=account_summary(self.status(),NOW)
        self.assertEqual(c['title'],'용던 · 심연 하드');self.assertEqual(c['progress'],'11 / 30회')
        self.assertAlmostEqual(c['bar'],11/30)
        c=account_summary(self.status(progress={'count':6,'total':30,'updated':NOW-180},energy_updated=NOW-180),NOW)
        self.assertEqual(c['progress'],'최근 6/30회 · 3분 전');self.assertIsNone(c['bar'])
        self.assertIn('번개 273 (3분 전)',c['resources'])

    def test_paused_text_explains_problem_without_internal_codes(self):
        s=self.status(paused=True,reason='tower_unknown_screen',state='unknown')
        c=account_summary(s,NOW)
        self.assertEqual(c['badge'],'관리 멈춤');self.assertIn('화면을 읽지 못해',c['note'])
        self.assertIsNone(c['bar']);self.assertNotIn('tower_unknown_screen',str(c))

    def test_command_timeout_has_accurate_reason(self):
        c=account_summary(self.status(paused=True,reason='remote_command_timeout',state='dungeon_home'),NOW)
        self.assertIn('시간',c['note'])
        self.assertNotIn('화면을 읽지 못해',c['note'])

    def test_arena_never_presents_old_dungeon_count_as_current(self):
        s=self.status(state='arena_battle',arena_phase='drain',wings=2)
        c=account_summary(s,NOW)
        self.assertEqual(c['title'],'아레나 전투 중');self.assertNotIn('11',c['progress'])
        s.update(state='dungeon_home',arena_phase='return')
        self.assertEqual(account_summary(s,NOW)['title'],'용던으로 복귀 중')

    def test_home_only_shows_connected_accounts_and_no_direct_purchase(self):
        workers=[SimpleNamespace(id='account1'),SimpleNamespace(id='account2')]
        replies=actions(home(workers))
        self.assertEqual([r['label'] for r in replies],['전체현황','1번 관리','2번 관리','전체 월드보스 시작','전체 탐색 8시간 시작','전체 챌린지 시작','전체 챌린지 중지','전체 일반아레나','전체 차원아레나','전체 월드아레나','전체 탐색 8시간','재로그인','통계','기록·설정'])
        self.assertFalse(any('충전' in r['messageText'] for r in replies))
        self.assertFalse(any('3번' in r['label'] for r in replies))

    def test_report_keeps_picture_short_text_and_account_scoped_navigation(self):
        workers=[SimpleNamespace(id='account1'),SimpleNamespace(id='account2')]
        for url in (None,'https://example.test/reports/random.png'):
            manager=SimpleNamespace(workers=workers,report_snapshot=lambda **unused:([self.status()],None,url))
            reply=Manager.channel_report(manager)['template']
            self.assertEqual(len(reply['outputs']),2 if url else 1)
            self.assertIn('simpleText',reply['outputs'][-1])
            actions=[r['messageText'] for r in reply['quickReplies']]
            self.assertEqual(actions,['현황','1번 현황','2번 현황','메뉴'])
            self.assertNotIn('결과 조회',actions)

    def test_ameria_balances_in_report_and_queries(self):
        from unittest.mock import Mock, patch
        from swmanager.channel_menu import account_menu
        from swmanager.channel_tools import handle
        from swmanager.dashboard import Dashboard
        from swmanager.reports import ameria_balance_text

        first = self.status(ameria_remaining=140, ameria_updated=NOW)
        second = self.status(id='account2', name='2번 계정', paused=True, reason='ameria_complete',
                             ameria_remaining=0, ameria_updated=NOW-180)
        self.assertIn('아메리아 축복 140개', ameria_balance_text(first, NOW))
        self.assertIn('아메리아 축복 0개 (마지막 확인 3분 전)', ameria_balance_text(second, NOW))
        self.assertEqual('아메리아 축복 미확인', ameria_balance_text(self.status(), NOW))
        workers = [SimpleNamespace(id=s['id'], name=s['name'], status=Mock(return_value=s))
                   for s in (first, second)]
        manager = SimpleNamespace(workers=workers, report_snapshot=lambda **_: ([first, second], None, None))
        commands = SimpleNamespace(manager=manager, worker=Mock(return_value=workers[1]))
        message = Manager.channel_report(manager)['template']['outputs'][-1]['simpleText']['text']
        # 2026-11-13 user: the overall report shows each account's Ameria remaining.
        self.assertIn('아메리아 140', message)
        self.assertIn('아메리아 0', message)
        self.assertIn('용던 연속전투 완료', message)
        account = account_menu(workers[1])
        self.assertNotIn('아메리아', account['template']['outputs'][0]['textCard']['description'])
        self.assertIn('2번 아메리아 조회', [item['messageText'] for item in actions(account)])
        reply = handle(commands, 'owner', '2번 아메리아 축복 조회')
        commands.worker.assert_called_once_with('account2')
        body = reply['template']['outputs'][0]['textCard']['description']
        self.assertIn('아메리아 축복 0개', body)
        self.assertNotIn('140개', body)
        overall = handle(commands, 'owner', '아메리아 조회')['template']['outputs'][0]['textCard']['description']
        self.assertIn('1번 계정 · 아메리아 축복 140개', overall)
        self.assertIn('2번 계정 · 아메리아 축복 0개', overall)
        dashboard = SimpleNamespace(open_panel=Mock(),label=Mock(),account_name=lambda worker:worker.name)
        Dashboard.ameria_dialog(dashboard, workers[0])
        self.assertIn('아메리아 축복 140개', dashboard.label.call_args.args[1])

    def test_death_entry_energy_wait_and_stop_have_distinct_headlines(self):
        from swmanager.reports import readable_summary
        status = self.status(dungeon='death', state='dungeon_list', progress={})
        self.assertIn('던전 30회 입장 준비', readable_summary(status, NOW)['headline'])
        status['dungeon_energy_wait'] = True
        self.assertIn('번개 회복 대기', readable_summary(status, NOW)['headline'])
        status.update(paused=True, reason='windows_emergency_stop')
        self.assertEqual(readable_summary(status, NOW)['headline'], '긴급정지')

    def test_report_time_is_consistent_across_all_fields(self):
        when=datetime.fromtimestamp(NOW,ZoneInfo('Asia/Seoul'))
        text=format_report([self.status()],when)
        self.assertIn('11 / 30회',text);self.assertNotIn('시간 전',text)

if __name__=='__main__':unittest.main()
