import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from PIL import Image
from swmanager.startup import StartupVision,preflight
from swmanager.reports import account_summary
import test_safety

ROOT=Path(__file__).resolve().parents[1];QA=ROOT/'qa-native/startup-20261028'

class StartupPriority(unittest.TestCase):
    def setUp(self):
        self.fixture=test_safety.SafetyTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.w=self.fixture.w;self.vision=StartupVision(ROOT/'profiles');self.w.rec.startup=self.vision

    def test_actual_ad_then_title_then_mail_for_all_three_accounts(self):
        for account in ('account1','account2','account3'):
            self.w.id=account;self.w.startup_route=None;self.w._startup_signature=None
            self.fixture.adb.taps.clear()
            for i,name in enumerate(('notice-checked','title','mail-two')):
                image=Image.open(QA/(name+'.png')).convert('RGB').resize((1000,562))
                self.fixture.adb.capture=lambda im=image:im
                self.assertTrue(preflight(self.w,image,10+i*12))
                self.assertTrue(preflight(self.w,image,16+i*12))
            self.assertEqual(len(self.fixture.adb.taps),3,account)
            self.assertEqual(self.w.state,'startup_mail')

    def test_saved_live_world_task_cannot_swallow_title(self):
        image=Image.open(QA/'title.png').convert('RGB');self.fixture.adb.capture=lambda:image
        self.w.world_cycle=SimpleNamespace(active=True,tick=Mock(side_effect=AssertionError('old battle must yield')))
        self.w._tick(10);self.w._tick(16)
        self.assertEqual(self.w.state,'startup_title');self.w.world_cycle.tick.assert_not_called()

    def test_manual_stop_and_purchase_do_not_allow_startup_input(self):
        image=Image.open(QA/'title.png').convert('RGB');self.fixture.adb.capture=lambda:image
        self.w.store.flag(self.w.id,'manual_pause','global_emergency_stop')
        preflight(self.w,image,10);preflight(self.w,image,16)
        self.assertFalse(self.fixture.adb.taps)
        self.w.store.flag(self.w.id,'manual_pause',False);self.w.operation='pending-purchase'
        preflight(self.w,image,22);self.assertFalse(self.fixture.adb.taps)

    def test_boot_prepare_gate_cannot_capture_or_touch_game(self):
        self.w.boot_preparing=True;self.fixture.adb.capture=Mock(side_effect=AssertionError('claimed by boot service'))
        self.w._tick(10);self.fixture.adb.capture.assert_not_called()

    def test_ad_changed_before_click_is_not_touched(self):
        image=Image.open(QA/'notice-checked.png').convert('RGB')
        preflight(self.w,image,10)
        self.fixture.adb.capture=lambda:Image.new('RGB',image.size)
        preflight(self.w,image,16);self.assertFalse(self.fixture.adb.taps)

    def test_three_accounts_and_sizes_keep_existing_start_and_mail_anchors(self):
        for account in ('account1','account2','account3'):
            for name,state in [('title','startup_title'),('mail-empty','startup_mail'),('mail-two','startup_mail'),('notice-checked','startup_notice')]:
                for size in ((1000,562),(1280,720),(1920,1080)):
                    with Image.open(QA/(name+'.png')) as image:
                        self.assertEqual(self.vision.facts(image.resize(size,Image.Resampling.LANCZOS))['state'],state,(account,name,size))

    def test_startup_status_is_shared_with_kakao_summary(self):
        row=account_summary({'id':'account3','daily_startup':{'phase':'android_wait','detail':'Android 부팅 확인 중'},'state':'waiting'})
        self.assertEqual(row['title'],'아침 자동 시작');self.assertIn('부팅',row['progress'])

    def test_today_three_devices_current_ads_have_verified_close_controls(self):
        for i in (1,2,3):
            path=ROOT/f'qa-native/daily-startup-20261117/account{i}-start.png'
            with Image.open(path) as image:
                for size in ((1000,562),(1280,720),(1920,1080)):
                    f=self.vision.facts(image.resize(size,Image.Resampling.LANCZOS))
                    self.assertEqual(f['state'],'startup_notice')
                    self.assertEqual(f['startup_action'],'startup_notice_close')
