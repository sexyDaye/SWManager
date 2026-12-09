import unittest,time
from swmanager.reports import readable_summary,format_report
from swmanager.report_image import lines_for,font,render_report
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import tempfile
class ReadableStatusTests(unittest.TestCase):
    def status(self,**extra):
        now=time.time()
        return dict(dict(id='account1',name='1번 계정',last_seen=now,state='running',dungeon='dragon',energy=3,energy_updated=now,wings=0,wings_updated=now,progress={'count':18,'total':30,'updated':now}),**extra)
    def test_paused_world_only_account_does_not_inherit_old_dragon_label(self):
        s=self.status(activity_mode='world_arena_only',state='waiting',paused=True,reason='user_pause',
            world_arena={'enabled':False,'phase':'stopped','automation_blocked':True,
                'halt_reason':'real_time_input_not_verified','summary':{'played':0}})
        c=readable_summary(s)
        self.assertEqual(c['title'],'월드아레나 · 입력 검증')
        self.assertEqual(c['headline'],'검증 준비 · 일시정지')
        self.assertIn('자동 매칭 차단',c['detail'])
        self.assertNotIn('용던',str(c))
        self.assertIn('월드아레나 날개',c['resources'])
        self.assertNotIn('18 / 30',str(c))
    def test_normal_dragon_account_does_not_inherit_old_rta_fault(self):
        s=self.status(activity_mode='normal',paused=True,reason='user_pause',
            world_arena={'enabled':False,'phase':'halted','automation_blocked':True,
                'halt_reason':'real_time_input_not_verified'})
        c=readable_summary(s)
        self.assertEqual(c['title'],'용던 · 심연 하드')
        self.assertEqual(c['headline'],'일시정지')
        self.assertNotIn('자동 매칭',str(c))
    def test_world_only_block_does_not_hide_trade_review_or_emergency(self):
        for extra,headline in [({'unresolved':['purchase']},'거래 결과 확인 필요'),
                ({'reason':'global_emergency_stop'},'긴급정지')]:
            s=self.status(activity_mode='world_arena_only',paused=True,
                world_arena={'automation_blocked':True},**extra)
            self.assertEqual(readable_summary(s)['headline'],headline)
    def test_resource_wait_says_why_and_how_it_resumes_without_old_progress(self):
        s=self.status(paused=True,reason='Insufficient crystals')
        c=readable_summary(s)
        self.assertEqual(c['headline'],'번개 회복 대기');self.assertIn('크리스탈',c['detail']);self.assertIn('자동 재개',c['next_step']);self.assertIsNone(c['bar'])
        text=format_report([s]);self.assertNotIn('18 / 30',text)
        self.assertNotIn('던전으로 복귀 중',text);self.assertNotIn('관리 멈춤',text);self.assertNotIn('일반 던전 자원 대기',text)
    def test_trade_review_and_explicit_stops_never_promise_automatic_resume(self):
        for extra in ({'unresolved':['purchase'],'reason':'Insufficient crystals'},{'reason':'user_pause'},{'reason':'global_emergency_stop'}):
            c=readable_summary(self.status(paused=True,**extra))
            self.assertNotIn('자동 재개',c['next_step']);self.assertIsNone(c['bar'])
    def test_all_thirty_counts_are_preserved_and_stale_values_never_look_live(self):
        for n in range(31):
            s=self.status(progress={'count':n,'total':30,'updated':time.time()})
            c=readable_summary(s);self.assertEqual(c['headline'],f'{n} / 30회')
            self.assertEqual(c['detail'],'');self.assertEqual(c['next_step'],'')
        s=self.status(progress={'count':28,'total':30,'updated':time.time()-600})
        c=readable_summary(s);self.assertIn('최근 28/30회',c['headline']);self.assertIsNone(c['bar'])
    def test_completed_collection_never_labels_normal_dungeon_as_information_scan(self):
        c=readable_summary(self.status(dimension={'enabled':False,'inspect_only':True}))
        self.assertEqual(c['title'],'용던 · 심연 하드');self.assertEqual(c['headline'],'18 / 30회')
        self.assertNotEqual(c['badge'],'정보 수집')
    def test_long_copy_wraps_without_shrinking_to_unreadable_type(self):
        text='자동 재개: 번개 회복 또는 날개 5개 이상'
        for line in lines_for(text,font(26),796):self.assertLessEqual(font(26).getlength(line),796)
    def test_kakao_account_text_omits_repeated_state_and_internal_codes(self):
        from swmanager.channel_menu import account_menu
        from types import SimpleNamespace
        s=self.status(paused=True,reason='unknown_screen_persisted',recovery_in_seconds=35)
        reply=account_menu(SimpleNamespace(status=lambda:s));card=reply['template']['outputs'][0]['textCard']
        self.assertIn('자동 재확인: 35초 후',card['description']);self.assertNotIn('unknown_screen',str(reply))
        self.assertLessEqual(len(card['description'].splitlines()),7)
