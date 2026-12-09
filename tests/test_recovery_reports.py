import json
import time
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import test_safety
from swmanager.vision import Observation, Recognizer
from swmanager.reports import interval_minutes, format_report, progress_text
from swmanager.notify import Notifier
from swmanager.app import Manager

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_safety.SafetyTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.w = self.fixture.w

    def screen(self, *args, **kwargs):
        self.fixture.screen(*args, **kwargs)

    def test_sale_without_stamp_verifies_empty_selection_then_restarts(self):
        self.screen('sell_confirm', {'sale_confirmed': True})
        self.screen('finished', now=1)
        self.assertEqual(self.w.last_action, 'open_sell')
        self.screen('sell_select', {'targets': '0'}, 2)
        self.screen('finished', now=3)
        self.screen('restart', {'repeat': 30}, 4)
        self.screen('running', now=5)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.fixture.store.unresolved('a1'), [])
        self.assertEqual(self.w.last_action, 'start')

    def test_sale_with_remaining_targets_never_reconfirms(self):
        self.screen('sell_confirm', {'sale_confirmed': True})
        self.screen('sold', now=1)
        self.screen('sell_select', {'targets': '1'}, 3)
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(len(self.fixture.adb.taps), 2)

    def test_sale_animation_retains_selected_targets_without_duplicate_confirmation(self):
        self.screen('sell_confirm',{'sale_confirmed':True},0)
        self.screen('sell_select',{'targets':1},.7)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.w.last_action,'confirm_sell')
        self.screen('finished',{'energy':1821},1.5)
        self.screen('sell_select',{'targets':0},2)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.w.last_action,'cancel_sell')
        self.assertEqual(self.fixture.store.unresolved('a1'),[])

    def test_late_sale_completion_recovers_after_pause_without_reselling(self):
        self.screen('sell_confirm',{'sale_confirmed':True},0)
        self.screen('sell_select',{'targets':1},3)
        self.assertTrue(self.w.paused.is_set())
        self.w.next_recovery_check=60
        self.fixture.rec.observation=Observation('finished',{'energy':1821},{})
        self.w.tick(60);self.w.tick(61)
        self.assertFalse(self.w.paused.is_set())
        self.screen('finished',{'energy':1821},62)
        self.screen('sell_select',{'targets':0},63)
        self.assertEqual(self.w.last_action,'cancel_sell')
        self.assertEqual(self.fixture.store.unresolved('a1'),[])

    def test_persistent_remaining_selection_does_not_auto_resume(self):
        self.screen('sell_confirm',{'sale_confirmed':True},0)
        self.screen('sell_select',{'targets':1},3)
        self.w.next_recovery_check=60
        self.fixture.rec.observation=Observation('sell_select',{'targets':1},{})
        self.w.tick(60);self.w.tick(61)
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(len(self.fixture.adb.taps),1)

    def test_selection_unchanged_for_a_minute_is_sold_once_more(self):
        # 2026-11-11 QA: a popup ate the confirmation; the runes stayed selected.
        self.screen('sell_confirm',{'sale_confirmed':True},0)
        self.screen('sell_select',{'targets':1},3)
        self.assertTrue(self.w.paused.is_set())
        self.fixture.rec.observation=Observation('sell_select',{'targets':1},{})
        self.w.next_recovery_check=60;self.w.tick(60);self.w.tick(61)
        self.assertTrue(self.w.paused.is_set())                  # first sighting: still waiting
        self.w.next_recovery_check=120;self.w.tick(120);self.w.tick(121)
        self.assertFalse(self.w.paused.is_set())                 # unchanged a minute later
        self.assertEqual(self.fixture.store.unresolved('a1'),[])
        self.screen('sell_select',{'targets':1},125)
        self.assertEqual(self.w.last_action,'sell')               # sold once more, as a new record

    def test_resume_sale_already_in_new_battle_keeps_audit_and_unblocks(self):
        oid = self.fixture.store.begin('a1', 'sale', 'session')
        self.w.operation = oid
        self.w.pause('transition_timeout')
        self.w.resume()
        self.screen('running')
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.fixture.store.unresolved('a1'), [])
        self.assertEqual(self.fixture.store.db.execute('select status from operations where id=?', (oid,)).fetchone()[0], 'unverified')
        self.assertEqual(self.fixture.adb.taps, [])

    def test_old_sold_stamps_still_check_new_rewards(self):
        self.screen('sold')
        self.assertEqual(self.w.last_action, 'open_sell')

    def test_additional_sale_warning_is_tracked_once(self):
        self.screen('sell_confirm', {'sale_confirmed': True})
        operation = self.w.operation
        self.screen('sale_warning', {'warning_confirmed': 'true'}, 1)
        self.assertEqual(self.w.last_action, 'confirm_sale_warning')
        self.assertEqual(self.w.operation, operation)
        with self.assertRaises(ValueError):
            self.w.operation = None
            self.w.plan(Observation('sale_warning', {'warning_confirmed':'true'}, {}))

    def test_animation_before_input_rechecks_without_pausing(self):
        self.fixture.rec.observation = Observation('finished', {}, {})
        self.w.streak = 1
        self.w.last_signature = json.dumps(['finished', {}], sort_keys=True)
        self.fixture.rec.changed = Observation('unknown', {}, {})
        self.w.tick(0)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.fixture.adb.taps, [])

    def test_transient_pause_recovers_after_two_safe_frames_without_input(self):
        self.w.pause('unknown_screen_persisted')
        self.w.next_recovery_check = 1
        self.fixture.rec.observation = Observation('running', {}, {})
        self.w.tick(1)
        self.assertTrue(self.w.paused.is_set())
        self.w.tick(2)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.fixture.adb.taps, [])

    def test_user_pause_and_unknown_screen_never_auto_resume(self):
        self.w.pause('user_pause')
        self.fixture.rec.observation = Observation('running', {}, {})
        self.w.tick(1); self.w.tick(2)
        self.assertTrue(self.w.paused.is_set())
        self.w.reason = 'transition_timeout'
        self.w.next_recovery_check = 3
        self.fixture.rec.observation = Observation('unknown', {}, {})
        self.w.tick(3); self.w.tick(4)
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.fixture.adb.taps, [])

    def test_numeric_pause_before_purchase_recovers_only_after_complete_frames(self):
        self.w.last_action='charge_shop'
        self.w.pause('Missing numeric evidence: balance')
        self.w.next_recovery_check=1
        self.fixture.rec.observation=Observation('shop',{'energy':'98'}, {})
        self.w.tick(1)
        self.assertTrue(self.w.paused.is_set())
        self.w.next_recovery_check=2
        self.fixture.rec.observation=Observation('shop',{'energy':'98','balance':'1246'}, {})
        self.w.tick(2)
        self.assertTrue(self.w.paused.is_set())
        self.w.tick(3)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.fixture.adb.taps,[])

    def test_numeric_pause_with_uncertain_purchase_never_rebuys(self):
        self.fixture.store.begin('a1','purchase','session',90,1,90)
        self.w.last_action='charge_shop'
        self.w.pause('Missing numeric evidence: balance')
        self.w.next_recovery_check=1
        self.fixture.rec.observation=Observation('shop',{'energy':'98','balance':'1246'}, {})
        self.w.tick(1); self.w.tick(2)
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.fixture.adb.taps,[])

class ReportTests(unittest.TestCase):
    def test_interval_validation(self):
        for value in (1, '15', 1440):
            self.assertEqual(interval_minutes(value), int(value))
        for value in (True, 0, -1, 1.5, 'nan', 'inf', 1441, 'abc'):
            with self.assertRaises(ValueError):
                interval_minutes(value)

    def test_report_uses_independent_counts_and_pause(self):
        statuses = [dict(name='1번 계정', state='running', paused=False, reason='', progress=dict(count=30, total=30, updated=time.time())),
                    dict(name='2번 계정', state='running', paused=True, reason='user_pause', progress=dict(count=20, total=30, updated=time.time()))]
        text = format_report(statuses)
        self.assertIn('30/30회', text)
        self.assertIn('20/30회', text)
        self.assertIn('일시정지', text)
        self.assertNotIn('게임 정지', text)
        self.assertLessEqual(len(text), 1000)
        self.assertIn('마지막 확인값', progress_text({'progress':dict(count=1,total=30,updated=0)}))

    def test_actual_count_and_reserved_stop_screens(self):
        base = Path(__file__).parents[1]
        r = Recognizer(base / 'profiles/account1.json')
        for file, count in [('latest-account1.png', 3), ('latest-account2.png', 1), ('check-account2.png', 9)]:
            with Image.open(base / 'captures' / file) as im:
                self.assertEqual(r.read_progress(im), {'count':count, 'total':30})
        for p in (base / 'data/screens').glob('*/*.png'):
            if p.name in {'21f2b220352d48df981f65c5b34724f5.png', 'b26e289ef44b48c289c176690d459892.png'}:
                with Image.open(p) as im:
                    self.assertEqual(r.recognize(im).state, 'running')

class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_safety.SafetyTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.m = Manager.__new__(Manager)
        self.m.cfg = {'_config_path':str(Path(self.fixture.temp.name)/'config.json')}
        Path(self.m.cfg['_config_path']).write_text(json.dumps({'mode':'live','accounts':[{'id':'keep'}]}))
        self.m.report_lock = threading.RLock()
        self.m.report_interval = 15
        self.m.next_report = 10
        self.m.last_manual_report = float('-inf')
        self.m.workers = [self.fixture.w]
        self.m.store = self.fixture.store
        self.m.notifier = self.fixture.notifier

    def test_settings_preserve_other_fields_and_reset_schedule(self):
        with patch('swmanager.app.time.monotonic', return_value=100):
            self.m.save_report_interval('20')
        raw=json.loads(Path(self.m.cfg['_config_path']).read_text())
        self.assertEqual(raw['accounts'], [{'id':'keep'}])
        self.assertEqual(raw['report_interval_minutes'],20)
        self.assertEqual(self.m.next_report,1300)
        with self.assertRaises(ValueError):self.m.save_report_interval(0)

    def test_due_report_queues_once_and_sets_next_deadline(self):
        class OneTick:
            calls=0
            def wait(self, seconds):
                self.calls+=1
                return self.calls>1
        self.m.report_stop=OneTick()
        with patch('swmanager.app.time.monotonic', return_value=20):
            self.m.report_loop()
        self.assertEqual(len(self.m.notifier.messages),1)
        self.assertEqual(self.m.notifier.messages[0][2]['kind'],'progress_report')
        self.assertEqual(self.m.next_report,920)

    def test_manual_report_deduplicates_rapid_clicks(self):
        with patch('swmanager.app.time.monotonic', return_value=100):
            self.m.send_report(manual=True)
            self.m.send_report(manual=True)
        self.assertEqual(len(self.m.notifier.messages),1)

    def test_report_queue_sends_payload_and_records_success(self):
        sent = threading.Event()
        class Sender:
            texts = []
            def send(self, eid, text):
                self.texts.append(text)
                sent.set()
        notifier = Notifier(self.m.store, {'enabled':False})
        sender = Sender()
        notifier.channel_sender = sender.send
        data = {'kind':'progress_report','text':'1번 계정: 30/30판 · 2번 계정: 20/30판'}
        eid = self.m.store.event('all', data)
        notifier.submit(eid, 'all', data)
        notifier.start()
        self.assertTrue(sent.wait(2))
        notifier.stop.set(); notifier.thread.join(2)
        self.assertEqual(sender.texts, [data['text']])
        self.assertEqual(self.m.store.db.execute('select notification from events where id=?',(eid,)).fetchone()[0], 'channel_sent')

if __name__ == '__main__':
    unittest.main()
