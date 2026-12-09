import json
import unittest
from pathlib import Path
from PIL import Image
import test_safety as fixtures
from swmanager.engine import validate_config
from swmanager.vision import Observation, Recognizer
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule


class RechargePriorityTests(unittest.TestCase):
    setUp = fixtures.SafetyTests.setUp
    worker = fixtures.SafetyTests.worker
    screen = fixtures.SafetyTests.screen

    def test_purchase_baseline_survives_restart_and_completion_is_not_rebought(self):
        facts = dict(product='III',gain=300,price=90,balance=1905,energy=7)
        self.screen('shop', facts, 0)
        self.screen('purchase_confirm', facts, 1)
        oid = self.w.operation
        self.assertEqual(self.store.purchase_context(oid), {'balance':1905,'energy':7})
        self.store.finish(oid, 'uncertain')
        w, adb, rec = self.worker('a1')
        rec.observation = Observation('purchase_done', {'completed':True,'balance':1815,'energy':307}, {})
        w.tick(0)
        self.assertFalse(w.paused.is_set())
        self.assertEqual(adb.taps, [])
        w.tick(1); w.tick(1.1)
        self.assertEqual(w.last_action, 'close_purchase')
        self.assertEqual(len(adb.taps), 1)
        self.assertEqual(self.store.unresolved('a1'), [])
        self.assertEqual(self.store.usage('a1', 'persistent-session'), (1,90))

    def test_restart_does_not_resolve_without_completion(self):
        oid = self.store.begin('a1','purchase','persistent-session',90,2,180)
        self.store.purchase_context(oid, {'balance':1905,'energy':7})
        for state, facts in [('purchase_done',{'balance':1814}),
                             ('purchase_confirm',{'balance':1815}),
                             ('running',{'energy':307}), ('macro_test',{})]:
            w, adb, rec = self.worker('a1')
            rec.observation = Observation(state,facts,{})
            self.assertFalse(w.restore_purchase())
            self.assertTrue(w.paused.is_set())
            self.assertEqual(adb.taps, [])
            self.assertEqual(len(self.store.unresolved('a1')), 1)

    def test_initial_completed_dialog_only_acknowledges_without_new_purchase(self):
        self.rec.profile['direct_recharge'] = True
        self.screen('purchase_done', {'completed':True,'balance':1815,'energy':307})
        self.assertEqual(self.w.last_action, 'close_purchase')
        self.assertEqual(self.store.usage('a1','persistent-session'),(0,0))
        self.screen('shop', {'energy':307,'balance':1815}, 1)
        self.assertEqual(self.w.last_action, 'close_shop')

    def test_saved_completion_proof_must_belong_to_same_interrupted_purchase(self):
        base=Path(__file__).parents[1]
        oid=self.store.begin('a1','purchase','persistent-session',90,2,180)
        self.store.purchase_context(oid, {'balance':1905,'energy':7})
        self.store.finish(oid,'uncertain')
        w, adb, rec=self.worker('a1')
        w.rec=Recognizer(base/'profiles/account1.json')
        adb.capture=lambda: Image.open(base/'captures/current-recovery.png').convert('RGB')
        proof=str(base/'captures/purchase-done-native.png')
        self.store.event('a1',{'operation_id':'another-purchase','screenshot':proof})
        self.assertFalse(w.restore_purchase())
        self.store.event('a1',{'operation_id':oid,'screenshot':proof})
        self.assertTrue(w.restore_purchase())
        self.assertEqual(self.store.unresolved('a1'),[])
        self.assertEqual(adb.taps,[])

    def test_native_shop_with_two_digit_energy_and_comma_balance(self):
        base=Path(__file__).parents[1]
        image=Image.open(base/'captures/shop-native-1903.png').convert('RGB')
        for account in ('account1','account2','account3'):
            rec=Recognizer(base/'profiles'/f'{account}.json')
            for size in ((1920,1080),(1280,720),(960,540)):
                o=rec.recognize(image.resize(size))
                self.assertEqual(o.state,'shop')
                self.assertEqual(o.facts.get('energy'),'81')
                self.assertEqual(o.facts.get('balance'),'1903')
                self.assertEqual(self.w.plan(o)[0],'select_product')

    def test_low_energy_precedes_sale_and_running_at_any_completion_count(self):
        for state in ('running', 'finished', 'sold'):
            for count in (1, 10, 20, 30):
                for energy in (0, 4, 99):
                    with self.subTest(state=state, count=count, energy=energy):
                        self.assertEqual(self.w.plan(Observation(state, {'energy': energy, 'count': count}, {})),
                                         ('open_charge', {'charge_method', 'shop'}))
        self.assertIsNone(self.w.plan(Observation('running', {'energy': 100}, {})))
        self.assertEqual(self.w.plan(Observation('finished', {'energy': 100}, {}))[0], 'open_sell')

    def test_shortage_message_prioritizes_charge_even_without_numeric_reading(self):
        self.assertEqual(self.w.plan(Observation('finished', {'energy_shortage': True}, {}))[0], 'open_charge')
        self.w.recharge_confirmed = True
        self.assertEqual(self.w.plan(Observation('finished', {'energy_shortage': True}, {}))[0], 'open_sell')

    def test_no_daily_cap_policy_still_records_each_purchase_and_returns_to_running(self):
        self.w.account['recharge'].update(automatic_policy='below_100', max_count=None, max_crystals=None)
        self.rec.profile['direct_recharge'] = True
        for cycle in range(3):
            t = cycle * 8
            balance = 1000 - cycle * 90
            facts = dict(product='III', gain='300', price='90', energy='99', balance=str(balance))
            self.screen('running', {'energy': '99'}, t)
            self.assertEqual(self.w.last_action, 'open_charge')
            self.screen('charge_method', now=t+1)
            self.screen('shop', facts, t+2)
            self.screen('purchase_confirm', facts, t+3)
            self.screen('purchase_done', {'completed': True, 'energy': '389', 'balance': str(balance-90)}, t+4)
            self.screen('shop', {**facts, 'energy': '389', 'balance': str(balance-90)}, t+5)
            self.assertEqual(self.w.last_action, 'close_shop')
            self.screen('running', {'energy': '389'}, t+6)
            self.assertFalse(self.w.paused.is_set())
            self.assertEqual(self.store.unresolved('a1'), [])
        self.assertEqual(self.store.usage('a1', 'persistent-session'), (3, 270))

    def test_dimmed_confirmation_uses_shop_balance_and_sells_before_restart(self):
        facts = dict(product='III', gain=300, price=90, energy=99, balance=103253)
        self.screen('shop', facts, 0)
        self.screen('purchase_confirm', {k:v for k,v in facts.items() if k != 'balance'}, 1)
        self.assertEqual(self.w.last_action, 'confirm_purchase')
        self.screen('purchase_done', {'completed':True}, 2)
        self.assertEqual(self.store.unresolved('a1'), [])
        self.screen('shop', {}, 3)
        self.screen('finished', {'energy':399}, 4)
        self.assertEqual(self.w.last_action, 'open_sell')
        self.screen('sell_select', {'targets':1}, 5)
        self.assertEqual(self.w.last_action, 'sell')
        self.screen('sell_confirm', {'sale_confirmed':True}, 6)
        self.screen('sold', {'energy':399}, 7)
        self.screen('sell_select', {'targets':0}, 8)
        self.screen('finished', {'energy':399}, 9)
        self.assertEqual(self.w.last_action, 'restart')
        self.assertEqual(self.store.unresolved('a1'), [])

    def test_completion_requires_dialog_without_balance_or_energy_reading(self):
        self.rec.profile['direct_recharge'] = True
        self.w.operation = self.store.begin('a1', 'purchase', self.w.period(), 90, 2, 180)
        self.w.baseline = {'balance': 1000, 'energy': 99}
        for energy in (0, 50, 300, 390, 500):
            self.assertEqual(self.w.plan(Observation('purchase_done', {'completed': True, 'balance': 910, 'energy': energy}, {}))[0], 'close_purchase')
        for facts in ({'completed': True, 'balance': 909}, {'completed': True}):
            self.assertEqual(self.w.plan(Observation('purchase_done', facts, {}))[0], 'close_purchase')
        with self.assertRaises(ValueError):
            self.w.plan(Observation('purchase_done', {'balance': 910}, {}))

    def test_unknown_after_purchase_stops_only_purchasing_account(self):
        self.screen('shop', dict(product='III', gain=300, price=90, balance=1000, energy=99))
        self.screen('purchase_confirm', dict(product='III', gain=300, price=90, balance=1000, energy=99), 1)
        self.rec.observation = Observation('unknown', {}, {})
        self.w.tick(2)
        self.assertFalse(self.w.paused.is_set())
        self.w.tick(4)
        self.assertEqual(self.w.reason, 'macro_test_suspected')
        self.assertFalse(self.emergency.is_set())
        self.assertTrue(self.notifier.messages)
        w2, adb2, rec2 = self.worker('a2')
        rec2.observation = Observation('finished', {}, {})
        w2.tick(2); w2.tick(2.1)
        self.assertEqual(len(adb2.taps), 1)
        self.assertFalse(w2.paused.is_set())

    def test_unreadable_amounts_never_authorize_purchase(self):
        for key in ('energy', 'balance'):
            facts = dict(product='III', gain=300, price=90, balance=1000, energy=99)
            facts.pop(key)
            if key=='energy':
                self.assertEqual(self.w.plan(Observation('shop',facts,{}))[0],'close_shop')
            else:
                with self.assertRaises(ValueError):
                    self.w.plan(Observation('shop', facts, {}))
        self.assertEqual(self.adb.taps, [])

    def test_startup_shop_single_digit_energy_can_recharge_without_previous_frame(self):
        base=Path(__file__).parents[1]
        image=Image.open(base/'captures/shop-native-energy2.png').convert('RGB')
        for account in ('account1','account2','account3'):
            rec=Recognizer(base/'profiles'/f'{account}.json')
            for size in ((1920,1080),(1280,720),(960,540)):
                o=rec.recognize(image.resize(size))
                self.assertEqual(o.state,'shop')
                self.assertEqual(o.facts.get('energy'),'2')
                self.assertEqual(o.facts.get('balance'),'1905')
                self.assertEqual(self.w.plan(o)[0],'select_product')

    def test_unreadable_energy_rechecks_shop_without_closing_or_buying(self):
        self.screen('shop',{'product':'III','gain':300,'price':90,'balance':1905},0)
        self.assertEqual(self.adb.taps,[])
        self.assertEqual(self.store.unresolved('a1'),[])
        self.screen('shop',{'product':'III','gain':300,'price':90,'balance':1905,'energy':2},1)
        self.assertEqual(self.w.last_action,'select_product')

    def test_shop_remaining_after_result_grace_stops_without_more_input(self):
        facts = dict(product='III', gain=300, price=90, balance=1000, energy=99)
        self.screen('shop', facts)
        self.screen('purchase_confirm', facts, 1)
        taps = len(self.adb.taps)
        self.rec.observation = Observation('shop', facts, {})
        self.w.tick(2)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(len(self.adb.taps), taps)
        self.w.tick(4)
        self.assertEqual(self.w.reason, 'macro_test_suspected')
        self.assertEqual(len(self.adb.taps), taps)

    def test_config_supports_below_100_policy_without_arbitrary_purchase_cap(self):
        cfg = json.loads((Path(__file__).parents[1] / 'config.json').read_text(encoding='utf-8'))
        for account in cfg['accounts']:
            if account['enabled']:
                account['recharge'].update(enabled=True, automatic_policy='below_100', max_count=None, max_crystals=None)
        self.assertEqual(len(validate_config(cfg)), 2)


class RechargeScreenTests(unittest.TestCase):
    def test_dimmed_native_purchase_done_at_multiple_resolutions(self):
        base=Path(__file__).parents[1]
        image=Image.open(base/'captures/purchase-done-native.png').convert('RGB')
        for account in ('account1','account2','account3'):
            rec=Recognizer(base/'profiles'/f'{account}.json')
            for size in ((1920,1080),(1280,720),(960,540),(2560,1440)):
                o=rec.recognize(image.resize(size))
                self.assertEqual(o.state,'purchase_done')
                self.assertEqual(o.facts, {'completed':True,'balance':'1815','energy':'307'})
    def test_supplied_purchase_screens_at_four_resolutions(self):
        base = Path(__file__).parents[1]
        expected = {'shop': ('shop', 33450, 106), 'confirm': ('purchase_confirm', 33450, 106),
                    'done': ('purchase_done', 33360, 400), 'after': ('shop', 33360, 400)}
        for account in ('account1', 'account2', 'account3'):
            rec = Recognizer(base / 'profiles' / (account+'.json'))
            for name, (state, balance, energy) in expected.items():
                with Image.open(base / 'captures/recharge-reference' / (name+'.png')) as image:
                    for size in ((626, 352), (1280, 720), (1920, 1080), (2560, 1440)):
                        with self.subTest(account=account, screen=name, size=size):
                            o = rec.recognize(image.resize(size))
                            self.assertEqual(o.state, state)
                            self.assertEqual(int(o.facts['balance']), balance)
                            self.assertEqual(int(o.facts['energy']), energy)
                            if state == 'purchase_done': self.assertTrue(o.facts['completed'])

    def test_native_dungeon_energy_readings_include_shortage_and_full_energy(self):
        base = Path(__file__).parents[1]
        rec = Recognizer(base / 'profiles/account1.json')
        expected = {'finished-energy-shortage-account2.png': 4, 'current-account1.png': 748,
                    'restart-step-account2.png': 530, 'running-account1.png': 370,
                    'complete-thirty-account1.png': 481, 'complete-thirty-account2.png': 216,
                    'before-stop-account2.png': 239, 'finished-account2.png': 539}
        for name, energy in expected.items():
            with self.subTest(screen=name), Image.open(base / 'captures' / name) as image:
                self.assertEqual(int(rec.recognize(image).facts['energy']), energy)
