import copy
import json
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from pathlib import Path
from PIL import Image
from swmanager.engine import Worker, validate_config
from swmanager.store import Store
from swmanager.vision import Observation, Recognizer
from swmanager.lock import ProcessLock
from swmanager.notify import Notifier, ApiError
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule


class FakeADB:
    def __init__(self):
        self.taps = []
        self.fail = False
    def capture(self):
        if self.fail:
            raise RuntimeError('Disconnected')
        return Image.new('RGB', (32, 32))
    def tap(self, xy):
        self.taps.append(xy)


class FakeRecognizer:
    def validate_live(self, *args):
        pass
    def __init__(self):
        self.observation = Observation('running', {}, {})
        self.profile = {'actions': {n: [4, 5] for n in (
            'open_sell', 'sell', 'confirm_sell', 'confirm_sale_warning', 'cancel_sell', 'restart', 'start',
            'open_charge', 'charge_shop', 'select_product', 'confirm_purchase',
            'close_purchase', 'cancel_purchase', 'close_shop')}}
        self.changed = None
        self.calls = 0
    def recognize(self, image):
        self.calls += 1
        return self.changed if self.changed and self.calls % 2 == 0 else self.observation


class FakeNotifier:
    def __init__(self):
        self.messages = []
    def submit(self, *args):
        self.messages.append(args)


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cfg = {'mode': 'live', 'poll_seconds': 0.01, 'stable_frames': 2,
                    'unknown_grace': 3, 'loading_grace': 4, 'transition_timeout': 5,
                    'data_dir': self.temp.name}
        self.store = Store(Path(self.temp.name) / 'ledger.db')
        self.addCleanup(self.store.db.close)
        self.notifier = FakeNotifier()
        self.emergency = threading.Event()
        self.w, self.adb, self.rec = self.worker('a1')

    def worker(self, account_id):
        a = {'id': account_id, 'serial': account_id, 'enabled': True,
             'sale_conditions_confirmed': True,
             'recharge': {'enabled': True, 'period': 'session', 'max_count': 2, 'max_crystals': 180}}
        adb, rec = FakeADB(), FakeRecognizer()
        w = Worker(a, self.cfg, adb, rec, self.store, self.notifier, self.emergency, 'persistent-session')
        return w, adb, rec

    def screen(self, state, facts=None, now=0):
        self.rec.observation = Observation(state, facts or {}, {'verified': True})
        self.w.tick(now)
        self.w.tick(now + .1)

    def test_graceful_shutdown_does_not_save_an_emergency_pause(self):
        from swmanager.windows_input import WindowsInputError
        from unittest.mock import patch

        def interrupted():
            self.w.stop.set()
            raise WindowsInputError('windows_emergency_stop')

        with patch.object(self.w, 'tick', side_effect=interrupted):
            self.w.run()
        self.assertFalse(self.store.flag(self.w.id, 'manual_pause'))

    def test_normal_sale_and_restart_once(self):
        self.screen('finished', {'count': '30', 'total': '30'})
        self.screen('sell_select', {'targets': '1'}, 1)
        self.screen('sell_confirm', {'sale_confirmed': True}, 2)
        self.assertEqual(len(self.store.unresolved('a1')), 1)
        self.screen('sold', now=3)
        self.screen('sell_select', {'targets': '0'}, 3.5)
        self.screen('sold', now=3.8)
        self.screen('restart', {'repeat': '30'}, 4)
        self.screen('running', now=5)
        self.assertEqual(len(self.adb.taps), 7)
        self.assertEqual(self.store.unresolved('a1'), [])
        self.w.tick(6)
        self.assertEqual(len(self.adb.taps), 7)

    def test_finished_battle_opens_sale_regardless_of_count(self):
        for count in (1, 10, 20, 30):
            self.assertEqual(self.w.plan(Observation('finished', {'count': str(count), 'total': '30'}, {})),
                             ('open_sell', {'sell_select'}))
        self.assertEqual(self.w.plan(Observation('finished', {}, {})), ('open_sell', {'sell_select'}))

    def test_finished_still_requires_sale_conditions(self):
        self.w.account['sale_conditions_confirmed'] = False
        with self.assertRaises(ValueError):
            self.w.plan(Observation('finished', {}, {}))

    def test_energy_shortage_explains_missing_recharge_setup_without_input(self):
        self.w.account['recharge']['enabled'] = False
        with self.assertRaisesRegex(ValueError, 'energy_recharge_setup_required'):
            self.w.plan(Observation('finished', {'energy_shortage': 'true'}, {}))
        self.assertEqual(self.adb.taps, [])

    def test_no_targets_skips_sale_without_looping(self):
        self.screen('finished', {'count': '30', 'total': '30'})
        self.screen('sell_select', {'targets': '0'}, 1)
        self.screen('finished', {'count': '30', 'total': '30'}, 2)
        self.assertEqual(self.w.last_action, 'restart')
        self.assertEqual(len(self.adb.taps), 3)

    def test_purchase_completed_dialog_and_return(self):
        f = {'product': 'III', 'price': '90', 'gain': '300', 'balance': '100', 'energy': '18'}
        self.screen('shop', f)
        self.screen('purchase_confirm', f, 1)
        self.assertEqual(self.store.usage('a1', 'persistent-session'), (1, 90))
        self.screen('purchase_done', {'completed': True}, 2)
        self.assertEqual(self.store.unresolved('a1'), [])
        self.screen('shop', now=3)
        self.assertEqual(self.w.last_action, 'close_shop')

    def test_wrong_price_no_input(self):
        f = {'product': 'III', 'price': '60', 'gain': '300', 'balance': '100'}
        with self.assertRaises(ValueError):
            self.w.plan(Observation('shop', f, {}))
        self.assertEqual(self.adb.taps, [])

    def test_insufficient_crystals_and_missing_evidence(self):
        for f in ({}, {'product': 'III', 'price': '90', 'gain': '300', 'balance': '89'}):
            with self.assertRaises(ValueError):
                self.w.check_charge(f)

    def test_limit_reserved_before_input_and_restart(self):
        oid = self.store.begin('a1', 'purchase', 'old-day', 90, 1, 90)
        restarted = Store(Path(self.temp.name) / 'ledger.db')
        self.addCleanup(restarted.db.close)
        self.assertEqual(restarted.unresolved('a1')[0][2], 'uncertain')
        self.assertEqual(restarted.usage('a1', 'new-day'), (1, 90))
        with self.assertRaises(ValueError):
            restarted.begin('a1', 'purchase', 'new-day', 90, 1, 90)
        restarted.reconcile(oid, 'confirmed')
        self.assertEqual(restarted.usage('a1', 'old-day'), (1, 90))

    def test_uncertain_purchase_does_not_repeat(self):
        f = {'product': 'III', 'price': '90', 'gain': '300', 'balance': '100', 'energy': '18'}
        self.screen('shop', f)
        self.screen('purchase_confirm', f, 1)
        self.rec.observation = Observation('unknown', {}, {})
        self.w.tick(2)
        self.w.tick(7)
        n = len(self.adb.taps)
        self.w.tick(8)
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(len(self.adb.taps), n)
        self.assertEqual(self.store.unresolved('a1')[0][2], 'uncertain')
        with self.assertRaises(ValueError):
            self.w.resume()

    def test_macro_test_immediately_stops_and_deduplicates(self):
        self.rec.observation = Observation('macro_test', {}, {})
        self.w.tick(0)
        self.w.tick(1)
        self.w.pause('macro_test')
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(len(self.notifier.messages), 1)
        self.assertEqual(self.adb.taps, [])

    def test_fresh_screen_change_cancels_action(self):
        self.rec.observation = Observation('finished', {'count': '30', 'total': '30'}, {})
        self.w.streak = 1
        self.w.last_signature = json.dumps(['finished', self.rec.observation.facts], sort_keys=True)
        self.rec.changed = Observation('macro_test', {}, {})
        self.w.tick(0)
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.adb.taps, [])

    def test_observe_and_dryrun_never_tap_or_spend(self):
        for mode in ('observe', 'dry_run'):
            self.cfg['mode'] = mode
            self.screen('finished', {'count': '30', 'total': '30'})
            self.assertEqual(self.adb.taps, [])
            self.assertEqual(self.store.usage('a1', 'persistent-session'), (0, 0))

    def test_loading_timeout_and_unknown_timeout(self):
        self.rec.observation = Observation('loading', {}, {})
        self.w.tick(0)
        self.w.tick(5)
        self.assertTrue(self.w.paused.is_set())
        self.w.resume()
        self.rec.observation = Observation('unknown', {}, {})
        self.w.tick(0)
        self.w.tick(4)
        self.assertTrue(self.w.paused.is_set())

    def test_three_workers_independent_with_one_paused(self):
        w2, adb2, r2 = self.worker('a2')
        w3, adb3, r3 = self.worker('a3')
        self.w.pause('simulated_disconnect')
        for w, r in ((w2, r2), (w3, r3)):
            r.observation = Observation('finished', {'count': '30', 'total': '30'}, {})
            w.tick(0)
            w.tick(.1)
        self.assertEqual(len(adb2.taps), 1)
        self.assertEqual(len(adb3.taps), 1)
        self.assertEqual(self.adb.taps, [])

    def test_one_two_three_enabled_accounts(self):
        cfg = json.loads((Path(__file__).parents[1] / 'config.example.json').read_text(encoding='utf-8'))
        for n in (1, 2, 3):
            for i, a in enumerate(cfg['accounts']):
                a['enabled'] = i < n
                a['serial'] = f'serial{i}' if i < n else ''
            self.assertEqual(len(validate_config(cfg)), n)
        cfg['accounts'][1]['window'] = copy.deepcopy(cfg['accounts'][0]['window'])
        with self.assertRaises(ValueError):
            validate_config(cfg)

    def test_global_stop_blocks_every_account(self):
        self.emergency.set()
        self.screen('finished', {'count': '30', 'total': '30'})
        self.assertEqual(self.adb.taps, [])
        with self.assertRaises(ValueError):
            self.w.resume()

    def test_record_failure_blocks_purchase_before_tap(self):
        self.w.baseline = {'balance': 100, 'energy': 18}
        self.rec.observation = Observation('purchase_confirm', {'product': 'III', 'price': '90', 'gain': '300', 'balance': '100', 'energy': '18'}, {})
        self.store.db.close()
        self.w.tick(0)
        with self.assertRaises(Exception):
            self.w.tick(.1)
        self.assertEqual(self.adb.taps, [])

    def test_connection_error_pauses_only_worker(self):
        self.adb.fail = True
        t = threading.Thread(target=self.w.run)
        t.start()
        time.sleep(.05)
        self.w.stop.set()
        t.join(1)
        self.assertTrue(self.w.paused.is_set())
        self.assertFalse(self.emergency.is_set())

    def test_process_lock_excludes_second_manager(self):
        with ProcessLock(Path(self.temp.name) / 'lock'):
            with self.assertRaises(ValueError):
                ProcessLock(Path(self.temp.name) / 'lock')

    def test_ambiguous_screens_are_unknown(self):
        p = Path(self.temp.name)
        Image.new('RGB', (4, 4), 'white').save(p / 'x.png')
        spec = {'size': [4, 4], 'signals': {'x': {'roi': [0, 0, 4, 4], 'template': 'x.png'}},
                'states': {s: {'all': ['x']} for s in ('running', 'finished')}}
        (p / 'profile.json').write_text(json.dumps(spec))
        r = Recognizer(p / 'profile.json')
        self.assertEqual(r.recognize(Image.new('RGB', (4, 4), 'white')).state, 'unknown')
        self.assertEqual(r.recognize(Image.new('RGB', (8, 4), 'white')).state, 'unknown')

    def test_reference_profile_cannot_run_live(self):
        r = Recognizer(Path(__file__).parents[1] / 'profiles/reference.json')
        with self.assertRaises(ValueError):
            r.validate_live(True, True)

    def test_notification_timeout_not_blindly_retried(self):
        class FailingKakao:
            calls = 0
            def send(self, eid, text):
                self.calls += 1
                raise ApiError(0)
        notifier = Notifier(self.store, {'enabled': False})
        sender = FailingKakao()
        notifier.channel_sender = sender.send
        eid = self.store.event('a1', {'reason': 'test'})
        notifier.submit(eid, 'a1', {'reason': 'test'})
        notifier.start()
        time.sleep(.1)
        notifier.stop.set()
        notifier.thread.join(1)
        self.assertEqual(sender.calls, 1)
        status = self.store.db.execute('SELECT notification FROM events WHERE id=?', (eid,)).fetchone()[0]
        self.assertEqual(status, 'channel_uncertain')

    def test_failing_input_keeps_purchase_pending_for_review(self):
        def fail(xy):
            raise RuntimeError('Input outcome uncertain')
        self.adb.tap = fail
        self.w.baseline = {'balance': 100, 'energy': 18}
        self.rec.observation = Observation('purchase_confirm', {'product': 'III', 'gain': '300', 'price': '90', 'balance': '100', 'energy': '18'}, {})
        self.w.tick(0)
        with self.assertRaises(RuntimeError):
            self.w.tick(.1)
        self.w.pause('input_outcome_uncertain')
        self.assertEqual(self.store.unresolved('a1')[0][2], 'uncertain')

    def test_invalid_sale_confirmation_value_does_not_sell(self):
        with self.assertRaises(ValueError):
            self.w.plan(Observation('sell_confirm', {'sale_confirmed': 'false'}, {}))

    def test_slow_account_does_not_block_other_thread(self):
        slow, slow_adb, slow_rec = self.worker('slow')
        fast, fast_adb, fast_rec = self.worker('fast')
        entered, release = threading.Event(), threading.Event()
        original = slow_adb.capture
        def blocking_capture():
            entered.set()
            release.wait(1)
            return original()
        slow_adb.capture = blocking_capture
        fast_rec.observation = Observation('finished', {'count': '30', 'total': '30'}, {})
        threads = [threading.Thread(target=w.run) for w in (slow, fast)]
        for t in threads:
            t.start()
        self.assertTrue(entered.wait(1))
        deadline = time.monotonic() + .5
        while not fast_adb.taps and time.monotonic() < deadline:
            time.sleep(.01)
        slow.stop.set()
        fast.stop.set()
        release.set()
        for t in threads:
            t.join(1)
        self.assertEqual(len(fast_adb.taps), 1)

    def test_adb_serial_is_used_and_binary_png_preserved(self):
        import io
        import subprocess
        from swmanager.adb import ADB
        buffer = io.BytesIO()
        Image.new('RGB', (5, 7), 'red').save(buffer, format='PNG')
        with patch('swmanager.adb.subprocess.run', return_value=subprocess.CompletedProcess([], 0, buffer.getvalue(), b'')) as run:
            im = ADB('adb.exe', 'actual-serial').capture()
            self.assertEqual(im.size, (5, 7))
            self.assertEqual(run.call_args.args[0], ['adb.exe', '-s', 'actual-serial', 'exec-out', 'screencap', '-p'])

    def test_kakao_refresh_retains_existing_refresh_token(self):
        from swmanager.notify import Kakao
        saved = {'access_token': 'fake-expired', 'refresh_token': 'fake-refresh', 'expires_at': 0}
        class FakeVault:
            def get_password(self, service, name):
                return json.dumps(saved) if name == 'oauth' else None
            def set_password(self, service, name, data):
                saved.update(json.loads(data))
        with patch('swmanager.notify.vault', return_value=FakeVault()), patch('swmanager.notify.post', return_value={'access_token': 'fake-new', 'expires_in': 3600}) as request:
            self.assertEqual(Kakao({'client_id': 'fake-client'}).token(), 'fake-new')
            self.assertEqual(saved['refresh_token'], 'fake-refresh')
            self.assertEqual(request.call_args.args[1]['grant_type'], 'refresh_token')

    def test_kakao_personal_chat_send_removed(self):
        from swmanager.notify import Kakao
        with patch('swmanager.notify.post') as request:
            with self.assertRaises(ValueError):Kakao({}).send('account paused')
            request.assert_not_called()

    def test_energy_100_and_above_skip_shop_purchase(self):
        for energy in (100, 101, 500, 800):
            self.assertEqual(self.w.plan(Observation('shop', {'energy': str(energy)}, {})),
                             ('close_shop', {'running', 'finished', 'sold', 'restart'}))
        self.assertEqual(self.store.usage('a1', 'persistent-session'), (0, 0))

    def test_energy_99_allows_verified_product(self):
        f = {'product': 'III', 'gain': '300', 'price': '90', 'balance': '100', 'energy': '99'}
        self.assertEqual(self.w.plan(Observation('shop', f, {}))[0], 'select_product')

    def test_energy_rises_to_100_before_confirmation_cancels(self):
        f = {'product': 'III', 'gain': '300', 'price': '90', 'balance': '100', 'energy': '99'}
        self.screen('shop', f)
        self.screen('purchase_confirm', {**f, 'energy': '100'}, 1)
        self.assertEqual(self.w.last_action, 'cancel_purchase')
        self.assertEqual(self.store.usage('a1', 'persistent-session'), (0, 0))
        self.screen('shop', {'energy': '100'}, 2)
        self.assertEqual(self.w.last_action, 'close_shop')

    def test_energy_unreadable_does_not_purchase(self):
        f = {'product': 'III', 'gain': '300', 'price': '90', 'balance': '100'}
        self.assertEqual(self.w.plan(Observation('shop', f, {}))[0], 'close_shop')
        with self.assertRaises(ValueError):
            self.w.plan(Observation('purchase_confirm', f, {}))
        self.assertEqual(self.adb.taps, [])

    def test_charge_guard_independently_blocks_high_energy(self):
        with self.assertRaises(ValueError):
            self.w.check_charge({'energy': '100'})


if __name__ == '__main__':
    unittest.main()
