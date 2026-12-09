import unittest
import time
from types import SimpleNamespace
from PIL import Image
from unittest.mock import patch
import test_remote_and_images as fixture
from swmanager.reports import interval_minutes
from swmanager.channel_menu import actions

class ConvenienceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.RemoteTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c=self.f.commands;self.m=self.f.m;self.w=self.f.w
        self.m.report_interval=15
        def save(value):self.m.report_interval=interval_minutes(value)
        self.m.save_report_interval=save
    def test_menu_read_only_and_limits(self):
        reply=self.c.handle('owner','편의 메뉴')
        self.assertEqual(len(actions(reply)),8)  # + World Boss batch start
        self.assertEqual(self.c.db.execute('SELECT count(*) FROM commands').fetchone()[0],0)
        self.assertEqual(self.f.f.adb.taps,[])

    def test_tree_account_branches_are_local_and_navigation_never_executes(self):
        for n in (2,3):
            w,unused,rec=self.f.f.worker(f'account{n}')
            w.name=f'{n}번 계정'
            self.m.workers.append(w)
        root=self.c.handle('owner','홈')
        self.assertEqual([r['messageText'] for r in actions(root)[:3]],
                         [f'{n}번 현황' for n in (1,2,3)])
        for n in (1,2,3):
            for text in (f'{n}번 현황',f'{n}번 관리 메뉴',f'{n}번 충전 메뉴',f'{n}번 던전 변경'):
                result=self.c.handle('owner',text)
                replies=actions(result)
                self.assertLessEqual(len(replies),6)
                self.assertTrue(all(r['messageText'].startswith(f'{n}번 ') or r['messageText'] in {'홈','현황','메뉴'} for r in replies))
                self.assertTrue(any(r['messageText'] in {'홈','현황','메뉴',f'{n}번 현황',f'{n}번 전투 메뉴'} for r in replies))
        self.assertEqual(self.c.db.execute('SELECT count(*) FROM commands').fetchone()[0],0)
        self.assertEqual(self.f.f.adb.taps,[])
    def test_cancel_only_owner_queued_and_never_running(self):
        self.c.handle('owner','1번 재개')
        self.c.db.execute("INSERT INTO commands VALUES('other','other','account2','purchase',?,'queued','')",(time.time()+300,))
        self.c.db.execute("INSERT INTO commands VALUES('active','owner','account3','purchase',?,'running','')",(time.time()+300,))
        self.assertIn('1건',self.c.handle('owner','대기 명령 취소'))
        self.assertEqual(dict(self.c.db.execute('SELECT id,status FROM commands'))['other'],'queued')
        self.assertEqual(dict(self.c.db.execute('SELECT id,status FROM commands'))['active'],'running')
        with patch.object(self.c.stop,'wait',side_effect=[False,True]):self.c.run()
        self.assertEqual(self.f.f.adb.taps,[])
    def test_report_interval_validation_and_free_query(self):
        self.assertIn('무료',self.c.handle('owner','보고 간격 5분'))
        self.assertEqual(self.m.report_interval,5)
        for value in ('0','1441'):
            with self.assertRaises(ValueError):self.c.handle('owner','보고 간격 '+value+'분')
        self.assertEqual(self.m.report_interval,5)
    def test_batch_pause_queues_without_clicks_and_resume_guard(self):
        self.c.handle('owner','전체 일시정지')
        self.assertFalse(self.w.paused.is_set())
        with patch.object(self.c.stop,'wait',side_effect=[False,True]):self.c.run()
        self.assertTrue(self.w.activity.active)
        self.assertEqual(self.w.activity.task['goal'],'pause')
        self.f.f.store.begin('account1','purchase','session',90,1,90)
        self.c.handle('owner','전체 재개')
        with patch.object(self.c.stop,'wait',side_effect=[False,True]):self.c.run()
        self.assertEqual(self.c.db.execute("SELECT status FROM commands WHERE action='resume'").fetchone()[0],'failed')
        self.assertEqual(len(self.f.f.store.unresolved('account1')),1)
    def test_purchase_history_shows_uncertain_and_cancelled(self):
        oid=self.f.f.store.begin('account1','purchase','session',90,1,90)
        self.f.f.store.finish(oid,'uncertain')
        self.assertIn('결과 확인 필요',self.c.handle('owner','1번 충전 내역'))
        self.assertIn('90',self.c.handle('owner','충전 내역'))
    def test_settings_and_absent_screen_are_read_only(self):
        self.w.account['recharge']['max_count']=None
        self.w.account['recharge']['max_crystals']=None
        self.assertIn('별도 한도 없음',self.c.handle('owner','설정'))
        self.assertNotIn('None',self.c.handle('owner','설정'))
        self.assertIn('개인 채팅 보고 비활성화',self.c.handle('owner','설정'))
        self.assertIn('이미지 연결이 준비되지 않았습니다',self.c.handle('owner','1번 화면'))
        with self.assertRaises(ValueError):self.c.handle('owner','3번 화면')
    def test_screen_publishes_snapshot_with_age(self):
        self.w.last_image=Image.new('RGB',(32,32));self.w.last_seen=time.time()-12
        self.m.cfg=self.f.f.cfg;self.m.cfg['remote_control']={'public_url':'https://example.test'}
        self.m.connector=SimpleNamespace(online=True)
        self.m.skill_server=SimpleNamespace(publish_image=lambda path,url:url+'/reports/test.png')
        reply=self.c.handle('owner','1번 화면')
        self.assertIn('초 전',reply['template']['outputs'][1]['simpleText']['text'])
        self.assertEqual(self.f.f.adb.taps,[])
    def test_result_for_disabled_account_does_not_fail(self):
        self.c.db.execute("INSERT INTO commands VALUES('old','owner','account3','pause',?,'succeeded','관리 일시정지')",(time.time()+300,))
        self.assertIn('account3',str(self.c.handle('owner','결과 조회')))
