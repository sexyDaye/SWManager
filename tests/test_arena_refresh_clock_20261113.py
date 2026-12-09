"""Screen countdown + 1 second, persistent clocks and readable background reports."""
import time
import unittest
from concurrent.futures import Future
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo
from PIL import Image
from swmanager.arena import ArenaCycle
from swmanager.framecache import normalized_rgb
from swmanager.reports import arena_refresh_text, readable_summary, format_report
from swmanager.tower_text import parse
from swmanager.vision import Observation, Recognizer
from tests import test_safety

ROOT=Path(__file__).resolve().parents[1]
WAIT=ROOT/'qa-native/arena-refresh-20261113/wait-01m55.png'


class ClockReaderTests(unittest.TestCase):
    def test_time_parser_accepts_only_a_single_bounded_countdown(self):
        for text,seconds in [('00:08',8),('리스트 갱신 (01:55)',115),('02:00',120),('00:00',0)]:
            self.assertEqual(parse(text,'arena_refresh_wait'),{'refresh_wait_seconds':seconds})
        for text in ('10','00:68','02:01','00:08 10','즉시 갱신 10','00:08 00:07','01:5'):
            self.assertIsNone(parse(text,'arena_refresh_wait'),text)

    def test_async_job_retains_capture_time_and_is_not_replaced_by_changing_digits(self):
        v=Recognizer(ROOT/'profiles/account1.json').arena.match
        raw=Image.open(WAIT).convert('RGB');im=normalized_rgb(raw)
        job=Future();v.refresh_job=job;v.refresh_attempts=1;v.refresh_captured_at=1000
        self.assertTrue(v.state(im,raw)['refresh_reading_pending'])
        self.assertIs(v.refresh_job,job)
        job.set_result({'refresh_wait_seconds':8})
        first=v.state(im,raw)
        with patch('swmanager.arena_match.time.time',return_value=1004):
            second=v.state(im,raw)
        self.assertEqual(first,second)
        self.assertEqual(first['refresh_read_at'],1000)
        self.assertEqual(first['refresh_wait_seconds'],8)
        self.assertNotIn('refresh_xy',first)  # no paid refresh input

    @unittest.skipUnless(__import__('os').name=='nt','Windows OCR')
    def test_actual_dialog_reads_115_seconds_for_every_account(self):
        raw=Image.open(WAIT).convert('RGB');im=normalized_rgb(raw)
        for account in ('account1','account2','account3'):
            v=Recognizer(ROOT/f'profiles/{account}.json').arena.match
            end=time.monotonic()+10
            while True:
                facts=v.state(im,raw)
                if 'refresh_wait_seconds' in facts:break
                self.assertLess(time.monotonic(),end,account)
                time.sleep(.05)
            self.assertEqual(facts['refresh_wait_seconds'],115,account)


class RefreshClockFlow(unittest.TestCase):
    def setUp(self):
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def worker(self,account):
        w,adb,rec=self.f.worker(account)
        w.last_image=Image.new('RGB',(1000,562))
        w.streak=2
        w.cfg['arena_rivals_enabled']=True
        a=w.arena_cycle;a.phase='drain';a.tap=Mock(return_value=True)
        return w,a

    def test_eight_seconds_overrides_old_long_wait_and_refreshes_at_nine_for_all_accounts(self):
        for account in ('account1','account2','account3'):
            with self.subTest(account=account):
                w,a=self.worker(account)
                a.match_scan={'refreshes':1,'refreshed_at':150,'refresh_after':280}
                facts={'close_xy':[733,117],'refresh_wait_seconds':8,'refresh_read_at':1000}
                with patch('swmanager.arena.time.time',return_value=1000):
                    a.tick_match(Observation('arena_refresh_wait',facts,{}),200)
                self.assertEqual(a.match_scan['refresh_after'],209)
                self.assertEqual(a.match_scan['refresh_ready_wall'],1009)
                self.assertEqual(a.match_scan['refreshes'],1)
                self.assertEqual(a.tap.call_args.args[1],'arena_refresh_close')
                a.match_scan={**a.match_scan,'idle_scrolls':3,'last_page':[]}
                a.last_match_rows=[];a.rival_scrolled_at=-1e9;a.tap.reset_mock()
                o=Observation('arena_match',{'wings':2,'match_rows':[],'refresh_xy':[771,135]}, {})
                a.tick_match(o,208.99)
                a.tap.assert_not_called()
                a.tick_match(o,209)
                self.assertEqual(a.tap.call_args.args[1],'arena_match_refresh')

    def test_ocr_processing_time_does_not_extend_the_countdown(self):
        w,a=self.worker('account1')
        with patch('swmanager.arena.time.time',return_value=1002):
            a.tick_match(Observation('arena_refresh_wait',{'close_xy':[733,117],
                'refresh_wait_seconds':8,'refresh_read_at':1000},{}),202)
        self.assertEqual(a.match_scan['refresh_after'],209)

    def test_read_in_progress_waits_for_ocr_before_closing_the_dialog(self):
        w,a=self.worker('account1')
        a.tick_match(Observation('arena_refresh_wait',{'close_xy':[733,117],'refresh_reading_pending':True},{}),200)
        a.tap.assert_not_called()

    def test_free_streak_confirmation_starts_cooldown_at_the_actual_refresh(self):
        w,a=self.worker('account1')
        a.match_scan={'refresh_pending':True,'refresh_tap':100}
        a._tick(Observation('arena_refresh_streak',{'arena_xy':[500,304]},{}),105)
        self.assertEqual(a.match_scan['refresh_tap'],105)

    def test_restart_and_background_service_preserve_the_same_deadline(self):
        for account in ('account1','account2','account3'):
            w,a=self.worker(account)
            with patch('swmanager.arena.time.time',return_value=1000):
                a.match_scan={'refreshes':1,'refresh_ready_wall':1009,'refresh_source':'screen'}
            # A process restart has a different monotonic clock origin.
            a.__dict__.pop('_match_scan',None)
            with patch('swmanager.arena.time.time',return_value=1003),patch('swmanager.arena.time.monotonic',return_value=9000):
                self.assertEqual(a.match_scan['refresh_after'],9006)
                a.set_phase('')  # background dungeon settlement
                self.assertEqual(a.match_scan['refresh_after'],9006)
                view=w.arena_refresh_view()
                self.assertEqual(view['ready_at'],1009)
                self.assertIn('00:06',arena_refresh_text({'arena_refresh':view},1003))
            a.set_phase('return')
            self.assertFalse(w.arena_refresh_view())


class RefreshPresentation(unittest.TestCase):
    def test_timer_runs_in_reports_even_on_other_screens(self):
        states=('arena_match','running','exploration_running')
        statuses=[]
        for i,state in enumerate(states,1):
            s={'id':f'account{i}','name':f'{i}번 계정','state':state,'last_seen':1000,
               'arena_refresh':{'ready_at':1009,'count':1,'max':3,'source':'screen'}}
            statuses.append(s)
            self.assertIn('00:09 남음',readable_summary(s,1000)['refresh'])
            self.assertIn('00:01 남음',readable_summary(s,1008)['refresh'])
            self.assertIn('갱신 가능',readable_summary(s,1009)['refresh'])
        text=format_report(statuses,datetime.fromtimestamp(1000,ZoneInfo('Asia/Seoul')))
        self.assertEqual(text.count('⏱ 리스트 갱신 · 00:09 남음 · 1/3회'),3)
        self.assertEqual(text.count('09:16:49 예정'),3)
        self.assertIn('\n    ⏱ ',text)

    def test_minutes_and_retry_are_clear_and_unknown_time_is_not_ready(self):
        self.assertIn('01:01',arena_refresh_text({'arena_refresh':{'ready_at':1061}},1000))
        self.assertIn('시간 재확인',arena_refresh_text({'arena_refresh':{'ready_at':1010,'source':'retry'}},1000))
        self.assertEqual(arena_refresh_text({'arena_refresh':{'count':0}},1000),'')


if __name__=='__main__':unittest.main()
