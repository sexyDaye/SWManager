"""Actual 18:08 stop: cancelled scout recharge leaves a raid detail window."""
from unittest.mock import patch
import time
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from swmanager.framecache import normalized_rgb
from swmanager.vision import Observation, Recognizer
from tests import test_safety

ROOT = Path(__file__).resolve().parents[1]
FRAME = ROOT / 'qa-native/exploration-exit-20261113/account1-raid-detail.png'
DETAIL = {'xy': [742, 456], 'close_xy': [870, 36], 'raid': 'chaos', 'difficulty': 5}


class ExitRecognition(unittest.TestCase):
    def test_default_two_hour_choice_exposes_verified_eight_hour_option_on_all_accounts(self):
        for account in ('account1', 'account2', 'account3'):
            rec = Recognizer(ROOT / f'profiles/{account}.json')
            rec.exploration.enabled = True
            for size in ((1000, 562), (1280, 720), (1920, 1080)):
                with self.subTest(account=account, size=size):
                    raw = Image.open(FRAME.with_name('account1-duration-live.png')).convert('RGB').resize(size)
                    o = rec.recognize(raw)
                    self.assertEqual(o.state, 'exploration_duration')
                    self.assertEqual((o.facts['hours'], o.facts['cost'], o.facts['eight_selected']), (8, 450, False))
                    hidden = normalized_rgb(raw).copy()
                    ImageDraw.Draw(hidden).rectangle((614, 262, 731, 292), fill='black')
                    self.assertNotEqual(rec.exploration.current_layout(hidden).get('state'), 'exploration_duration')

    def test_actual_failure_is_recognized_for_every_account_and_resolution(self):
        for account in ('account1', 'account2', 'account3'):
            rec = Recognizer(ROOT / f'profiles/{account}.json')
            rec.exploration.enabled = True
            rec.exploration.raid_target = True
            for size in ((1000, 562), (1280, 720), (1920, 1080)):
                with self.subTest(account=account, size=size):
                    im = Image.open(FRAME).convert('RGB').resize(size)
                    o = rec.recognize(im)
                    self.assertEqual(o.state, 'exploration_raid_detail')
                    self.assertEqual(o.facts, DETAIL)

    def test_detail_requires_all_anchors_and_an_active_exploration(self):
        rec = Recognizer(ROOT / 'profiles/account1.json')
        v = rec.exploration
        im = normalized_rgb(Image.open(FRAME).convert('RGB'))
        self.assertNotEqual(v.facts(im, im).get('state'), 'exploration_raid_detail')
        v.enabled = True
        self.assertEqual(v.facts(im, im).get('state'), 'exploration_raid_detail')
        for box in ((438, 19, 561, 47), (849, 16, 891, 55),
                    (692, 440, 785, 472), (76, 64, 111, 91)):
            altered = im.copy()
            ImageDraw.Draw(altered).rectangle(box, fill='black')
            self.assertNotEqual(v.facts(altered, altered).get('state'), 'exploration_raid_detail', box)
        # Other scout views must keep their existing classification.
        for path in (ROOT / 'qa-native/scout-20261104').glob('*.png'):
            raw = Image.open(path).convert('RGB')
            self.assertNotEqual(v.facts(raw, normalized_rgb(raw)).get('state'),
                                'exploration_raid_detail', path.name)


class ExitFlow(unittest.TestCase):
    def setUp(self):
        self.fx = test_safety.SafetyTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def worker(self, account):
        w, adb, rec = self.fx.worker(account)
        rec.profile['size'] = [1000, 562]
        w.account['exploration'] = {'target': 'chaos5', 'recharge_enabled': True}
        w.exploration_cycle.begin()
        return w, adb, rec

    def step(self, w, rec, state, facts, now):
        w.streak = 2
        rec.observation = Observation(state, facts, {})
        w.exploration_cycle.tick(rec.observation, now)
        return w.last_action

    def test_insufficient_funds_closes_every_layer_without_stopping_any_account(self):
        for account in ('account1', 'account2', 'account3'):
            with self.subTest(account=account):
                w, adb, rec = self.worker(account)
                c = w.exploration_cycle
                c.task.update(sale_verified=True, verified_restart_target=True, verified_raid_cost=450)
                shop = {'xy': [830, 389], 'product': 'IV', 'gain': 500,
                        'price': 150, 'balance': 149, 'energy': 4}
                self.assertEqual(self.step(w, rec, 'exploration_shop', shop, 10), 'close_exploration_shop')
                duration = {'hours': 8, 'cost': 450, 'eight_selected': True,
                            'xy': [410, 416], 'close_xy': [591, 416]}
                self.assertEqual(self.step(w, rec, 'exploration_duration', duration, 13),
                                 'close_exploration_preparation')
                self.assertEqual(self.step(w, rec, 'exploration_raid_detail', DETAIL, 16),
                                 'close_exploration_raid_detail')
                self.assertEqual(self.step(w, rec, 'exploration_lobby', {'xy': [933, 81]}, 19),
                                 'close_exploration_lobby')
                self.step(w, rec, 'dungeon_home', {'energy': 4, 'wings': 1}, 22)
                self.assertFalse(c.active)
                self.assertTrue(c.task['funds_wait'])
                self.assertFalse(w.paused.is_set())
                self.assertFalse(w.store.unresolved(account))
                self.assertEqual(len(adb.taps), 4)

    def test_verified_chaos_detail_can_open_duration_but_other_targets_only_close(self):
        w, adb, rec = self.worker('account1')
        self.assertEqual(self.step(w, rec, 'exploration_raid_detail', DETAIL, 10),
                         'open_exploration_duration')
        self.assertTrue(w.exploration_cycle.task['verified_restart_target'])
        w.exploration_cycle.begin()
        self.assertEqual(self.step(w, rec, 'exploration_raid_detail',
                                   {'xy': DETAIL['xy'], 'close_xy': DETAIL['close_xy']}, 13),
                         'close_exploration_raid_detail')

    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_192_crystals_recharges_scout_for_every_account(self):
        for account in ('account1', 'account2', 'account3'):
            w, adb, rec = self.worker(account)
            w.exploration_cycle.task['verified_raid_cost'] = 450
            shop = {'xy': [830, 389], 'product': 'IV', 'gain': 500,
                    'price': 150, 'balance': 192, 'energy': 4}
            self.assertEqual(self.step(w, rec, 'exploration_shop', shop, 10), 'select_exploration_product_iv')
            self.assertEqual(self.step(w, rec, 'exploration_purchase', dict(shop, xy=[414, 344]), 13),
                             'confirm_exploration_purchase')

    def test_waiting_scout_does_not_capture_normal_dungeon_charge_dialog(self):
        from types import SimpleNamespace
        for account in ('account1', 'account2', 'account3'):
            w, adb, rec = self.worker(account)
            w.exploration_cycle.task.update(enabled=False, funds_wait=True, phase='exit')
            rec.exploration = SimpleNamespace(enabled=True, resource_probe=False)
            rec.observation = Observation('running', {}, {})
            w.tick(10)
            self.assertFalse(rec.exploration.enabled)
            self.assertTrue(rec.exploration.resource_probe)

    def test_funds_wait_rechecks_actual_shop_when_home_balance_is_unreadable(self):
        for account in ('account1', 'account2', 'account3'):
            w, adb, rec = self.worker(account)
            c = w.exploration_cycle
            c.task.update(enabled=False, phase='exit', funds_wait=True)
            self.assertEqual(self.step(w, rec, 'dungeon_home', {'menu': 'repeat'}, 10), 'open_exploration')
            self.assertTrue(c.active)
            self.assertFalse(w.store.unresolved(account))
            c.task.update(enabled=False, phase='exit', funds_wait=True, retry_after=time.time()+600)
            taps = len(adb.taps)
            self.step(w, rec, 'dungeon_home', {'menu': 'repeat'}, 13)
            self.assertEqual(len(adb.taps), taps)
            self.assertFalse(c.active)

    def test_initial_repeat_preparation_returns_home_below_fifty_for_all_accounts(self):
        from swmanager.dungeons import transition
        for account in ('account1', 'account2', 'account3'):
            for target in ('dragon', 'giant', 'death', 'raid'):
                w, adb, rec = self.worker(account)
                w.exploration_cycle.task['enabled'] = False
                w.arena_cycle.enter_energy_hold('test')
                w.remote_ticket = {'id': 'initial-'+account, 'action': 'dungeon:'+target, 'initial': True,
                                   'callback': lambda *args: None, 'phase': 'requested', 'expires': 1e12}
                facts = {'dungeon': target, 'difficulty': 'hard', 'repeat': '30', 'energy': '49'}
                if target == 'raid': facts['raid_screen'] = 'preparation'
                action = transition(w, Observation('restart', facts, {}))
                self.assertEqual(action[0], 'raid_cancel_preparation' if target == 'raid' else 'cancel_preparation')
                self.assertTrue(w.remote_ticket['home_only'])
                transition(w, Observation('dungeon_home', {}, {}))
                self.assertIsNone(w.remote_ticket)
                self.assertTrue(w.arena_cycle.energy_hold['settled'])
                self.assertFalse(w.paused.is_set())
                # Exactly 50 permits a new batch.
                w.remote_ticket = {'id': 'initial-next', 'action': 'dungeon:dragon', 'initial': True,
                                   'callback': lambda *args: None, 'phase': 'requested', 'expires': 1e12}
                self.assertEqual(transition(w, Observation('restart', {'dungeon': 'dragon', 'difficulty': 'hard',
                                                                     'repeat': '30', 'energy': '50'}, {}))[0], 'start')

    def test_existing_stop_recovers_only_from_fresh_verified_exit_with_no_pending_work(self):
        for account in ('account1', 'account2', 'account3'):
            w, adb, rec = self.worker(account)
            c = w.exploration_cycle
            c.task.update(phase='exit', funds_wait=True, sale_verified=True,
                          unknown_since=time.time()-1000)
            w.pause('exploration_screen_unverified')
            rec.observation = Observation('exploration_raid_detail', DETAIL, {})
            self.assertTrue(c.recover(rec.observation), account)
            self.assertFalse(w.paused.is_set())
            self.assertNotIn('unknown_since', c.task)
            self.assertFalse(adb.taps)

    def test_recovery_preserves_manual_stops_pending_operations_and_changed_frames(self):
        for gate in ('manual', 'emergency', 'stop', 'purchase', 'start', 'ledger', 'changed', 'unknown'):
            with self.subTest(gate=gate):
                w, adb, rec = self.worker('account1')
                c = w.exploration_cycle
                c.task.update(phase='exit', funds_wait=True)
                w.pause('exploration_screen_unverified')
                o = Observation('exploration_raid_detail', DETAIL, {})
                rec.observation = o
                if gate == 'manual': w.store.flag(w.id, 'manual_pause', True)
                elif gate == 'emergency': w.emergency.set()
                elif gate == 'stop': w.stop.set()
                elif gate == 'purchase': c.task['purchase_sent'] = True
                elif gate == 'start': c.task['start_sent'] = True
                elif gate == 'ledger':
                    w.operation = w.store.begin(w.id, 'purchase', 'test', 150, 1, 150)
                elif gate == 'changed': rec.observation = Observation('unknown', {}, {})
                elif gate == 'unknown': o = Observation('unknown', {}, {})
                self.assertFalse(c.recover(o))
                self.assertTrue(w.paused.is_set())
                self.assertFalse(adb.taps)
                # The fixture intentionally shares an emergency event / store.
                w.emergency.clear()
                w.store.flag(w.id, 'manual_pause', False)
                for oid, _, _ in w.store.unresolved(w.id): w.store.finish(oid, 'cancelled')


if __name__ == '__main__':
    unittest.main()
