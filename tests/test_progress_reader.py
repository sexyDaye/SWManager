import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image, ImageEnhance
from swmanager.vision import Recognizer
from tests import test_safety as fixtures

class ProgressReaderTests(unittest.TestCase):
    def test_real_account2_failure_at_all_supported_sizes_and_brightness(self):
        root = Path(__file__).parents[1]
        with Image.open(root/'captures/windows-progress-account2-regression.png') as original:
            for n in (1, 2, 3):
                reader = Recognizer(root/f'profiles/account{n}.json')
                for size in ((630,354), (878,494), (1002,564), (1264,711), (1920,1080)):
                    for brightness in (.8, 1, 1.15):
                        with self.subTest(account=n,size=size,brightness=brightness):
                            image = ImageEnhance.Brightness(original.resize(size,Image.Resampling.LANCZOS)).enhance(brightness)
                            self.assertEqual(reader.read_progress(image), {'count':27,'total':30})

    def test_every_count_uses_digit_matching_across_resolutions(self):
        reader = Recognizer('profiles/account2.json')
        for count in range(31):
            image = Image.new('RGB',(1920,1080),(70,43,25))
            for i,digit in enumerate(f'{count}/30'):
                glyph = np.asarray(reader.digits[digit][0],dtype=np.uint8)*255
                image.paste(Image.fromarray(glyph).convert('RGB'),(325+i*25,242))
            for size in ((630,354),(878,494),(1002,564),(1264,711),(1920,1080)):
                with self.subTest(count=count,size=size):
                    self.assertEqual(reader.read_progress(image.resize(size,Image.Resampling.LANCZOS)), {'count':count,'total':30})

    def test_blank_or_overlay_does_not_invent_a_count(self):
        reader = Recognizer('profiles/account2.json')
        self.assertIsNone(reader.read_progress(Image.new('RGB',(878,494),(40,30,20))))
        self.assertIsNone(reader.read_progress(Image.open('captures/windows-sale-warning-hover-regression.png')))

class ProgressRetentionTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.SafetyTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.worker = fixture.w

    def test_failed_read_preserves_value_and_timestamp(self):
        self.worker.record_progress({'count':23,'total':30})
        previous = dict(self.worker.progress)
        self.worker.record_progress(None)
        self.assertEqual(self.worker.progress,previous)
        self.assertFalse(self.worker.paused.is_set())

    def test_backward_or_new_cycle_requires_two_consecutive_readings(self):
        self.worker.record_progress({'count':23,'total':30})
        self.worker.record_progress({'count':2,'total':30})
        self.assertEqual(self.worker.progress['count'],23)
        self.worker.record_progress(None)
        self.worker.record_progress({'count':2,'total':30})
        self.assertEqual(self.worker.progress['count'],23)
        self.worker.record_progress({'count':2,'total':30})
        self.assertEqual(self.worker.progress['count'],2)
        self.worker.record_progress({'count':19,'total':30})
        self.assertEqual(self.worker.progress['count'],19)

    def test_invalid_counts_do_not_replace_verified_count(self):
        self.worker.record_progress({'count':23,'total':30})
        for result in ({'count':31,'total':30},{'count':1,'total':0},{'count':True,'total':30},{'count':1,'total':31}):
            self.worker.record_progress(result)
            self.assertEqual(self.worker.progress['count'],23)

    def test_brief_clean_shop_after_purchase_only_waits_for_completion(self):
        from swmanager.vision import Observation
        w = self.worker
        w.operation = w.store.begin(w.id,'purchase',w.period(),90,1,90)
        w.last_action = 'confirm_purchase'
        w.purchase_confirmation_at = 0
        w.rec.observation = Observation('shop', {'energy':97,'balance':32962,'product':'III','gain':300,'price':90}, {})
        w.tick(.3)
        self.assertFalse(w.paused.is_set())
        self.assertEqual(w.device.taps, [])
        w.tick(3)
        self.assertTrue(w.paused.is_set())
        self.assertEqual(w.device.taps, [])

    def test_telemetry_can_refresh_without_authorizing_unknown_screen_input(self):
        from swmanager.vision import Observation
        w = self.worker
        w.rec.observation = Observation('unknown', {}, {})
        w.rec.read_progress = lambda image: {'count':8,'total':30}
        w.tick(0)
        self.assertEqual(w.progress['count'],8)
        self.assertEqual(w.state,'unknown')
        self.assertEqual(w.device.taps,[])

    def test_running_return_hover_does_not_hide_progress_all_profiles(self):
        root = Path(__file__).parents[1]
        with Image.open(root/'captures/windows-running-return-hover.png') as image:
            for n in (1,2,3):
                reader = Recognizer(root/f'profiles/account{n}.json')
                self.assertEqual(reader.recognize(image).state,'running')
                self.assertEqual(reader.read_progress(image), {'count':8,'total':30})

    def test_purchase_fade_waits_without_input_then_accepts_explicit_completion(self):
        from swmanager.vision import Observation
        w = self.worker
        w.operation = w.store.begin(w.id,'purchase',w.period(),90,1,90)
        w.last_action = 'confirm_purchase'
        w.purchase_confirmation_at = 0
        w.rec.observation = Observation('unknown', {}, {})
        w.tick(.3)
        self.assertFalse(w.paused.is_set())
        self.assertEqual(w.device.taps, [])
        w.rec.observation = Observation('macro_test', {}, {})
        w.tick(.4)
        self.assertTrue(w.paused.is_set())
        self.assertEqual(w.reason,'macro_test')
        self.assertEqual(w.device.taps, [])

    def test_recovery_observations_refresh_values_without_unknown_screen_clicks(self):
        from swmanager.vision import Observation
        w = self.worker
        w.pause('unknown_screen_persisted')
        w.next_recovery_check = 0
        w.rec.observation = Observation('unknown', {'energy':'368'}, {})
        w.rec.read_progress = lambda image: {'count':8,'total':30}
        w.check_recovery(1)
        self.assertEqual(w.progress['count'],8)
        self.assertEqual(w.last_energy,'368')
        self.assertIsNotNone(w.energy_seen)
        self.assertTrue(w.paused.is_set())
        self.assertEqual(w.device.taps,[])

    def test_recovery_requires_two_normal_observations_but_refreshes_first(self):
        from swmanager.vision import Observation
        w = self.worker
        w.pause('transition_timeout')
        w.next_recovery_check = 0
        w.rec.observation = Observation('running', {'energy':'374'}, {})
        w.rec.read_progress = lambda image: {'count':7,'total':30}
        w.check_recovery(1)
        self.assertEqual(w.progress['count'],7)
        self.assertEqual(w.last_energy,'374')
        self.assertTrue(w.paused.is_set())
        w.check_recovery(1.1)
        self.assertFalse(w.paused.is_set())
        self.assertEqual(w.device.taps,[])

    def test_stalled_battle_is_not_reported_as_running_and_sends_no_taps(self):
        w = self.worker
        w.tick(0)
        w.tick(61)
        self.assertTrue(w.frame_stalled)
        self.assertEqual(w.status()['state'],'screen_stalled')
        self.assertEqual(w.status()['reason'],'screen_stalled')
        self.assertEqual(w.device.taps,[])

    def test_moving_battle_or_dialog_clears_stalled_flag(self):
        w = self.worker
        image = Image.new('RGB',(320,180),'black')
        w.observe_battle_motion(image,'running',0)
        w.observe_battle_motion(image,'running',61)
        self.assertTrue(w.frame_stalled)
        w.observe_battle_motion(Image.new('RGB',(320,180),'white'),'running',62)
        self.assertFalse(w.frame_stalled)
        w.observe_battle_motion(image,'running',63)
        w.observe_battle_motion(image,'running',124)
        self.assertTrue(w.frame_stalled)
        w.observe_battle_motion(image,'purchase_done',125)
        self.assertFalse(w.frame_stalled)
