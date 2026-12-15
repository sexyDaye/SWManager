"""User 2026-12-15 23:2x: "시탑에서 번개 부족하면 무한루프에 빠지던데 시탑한정으로 60개 크리스탈로 계속번충하도록
해요 노말, 하드대상". Crystals stay off for everything else; a Trial shortage may buy II (200/60) repeatedly, under a
daily safety limit. When it cannot be bought the batch waits 10 minutes instead of looping every 4 s."""
import time
import unittest

import test_safety as safety
from swmanager import crystal_policy
from swmanager.vision import Observation

ACCOUNTS = ('account1', 'account2', 'account3')
II = {'product': 'II', 'gain': 200, 'price': 60, 'balance': 927, 'energy': 3}
III = {'product': 'III', 'gain': 300, 'price': 90, 'balance': 927, 'energy': 3}


class TowerCrystal(unittest.TestCase):
    def setUp(self):
        self.f = safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.assertFalse(crystal_policy.allowed(self.f.cfg))

    def each(self, **task):
        for account in ACCOUNTS:
            w, adb, rec = self.f.worker(account)
            w.tower_cycle.task = {'enabled': True, 'target': 'normal', 'mode': 'normal', 'verified_mode': 'normal',
                                  'cleared': {}, **task}
            yield w, adb, rec

    def test_tower_shortage_buys_ii_but_nothing_else_for_every_account(self):
        for w, _, _ in self.each(energy_detour=True):
            self.assertTrue(w.tower_charge_authorized(), w.id)
            self.assertEqual(w.plan(Observation('energy_required', {}, {}))[0], 'open_charge')
            self.assertEqual(w.plan(Observation('shop', dict(II), {}))[0], 'select_product')
            self.assertEqual(w.baseline['price'], 60)
            for wrong in ({'price': 90}, {'gain': 300}, {'product': 'III'}, {'balance': 59}):
                with self.assertRaises(ValueError):w.check_charge({**II, **wrong})
            w.tower_cycle.task['energy_detour'] = False           # no Tower shortage -> no purchase
            self.assertFalse(w.tower_charge_authorized())
            with self.assertRaisesRegex(ValueError, 'crystal_spending_disabled'):w.check_charge(dict(II))
            w.tower_cycle.task['enabled'] = False; w.tower_cycle.task['energy_detour'] = True
            self.assertFalse(w.tower_charge_authorized())        # Tower not running -> no purchase

    def test_daily_limit_and_config_off(self):
        for w, _, _ in self.each(energy_detour=True):
            for _ in range(crystal_policy.TOWER_DAILY_MAX):
                self.assertTrue(w.tower_charge_authorized())
                crystal_policy.note_tower_purchase(self.f.store, w.id)
            self.assertFalse(w.tower_charge_authorized(), w.id)
        w, _, _ = next(self.each(energy_detour=True))
        self.f.store.flag(w.id, crystal_policy.TOWER_DAILY_FLAG, {})
        self.assertTrue(w.tower_charge_authorized())
        w.cfg['tower_crystal_recharge'] = False
        self.assertFalse(w.tower_charge_authorized())

    def test_unbought_shop_waits_ten_minutes_instead_of_restarting(self):
        for w, adb, rec in self.each(energy_detour=True, inflight=True, batch_start=36, batch_end=40):
            w.cfg['tower_crystal_recharge'] = False                 # charging impossible
            self.assertEqual(w.plan(Observation('shop', dict(III), {}))[0], 'close_shop')
            self.assertTrue(w.tower_shop_unbought)
            w.tower_shop_unbought = False
            w.tower_cycle.task['energy_detour'] = True
            w.plan(Observation('shop', dict(III), {}))
            # the execution hook: close_shop with the marker -> wait
            w.tower_cycle.wait_for_energy() if w.tower_shop_unbought else None
            t = w.tower_cycle.task
            self.assertGreater(t['energy_wait_until'], time.time() + 590)
            self.assertFalse(t['inflight']); self.assertNotIn('energy_detour', t)
            before = len(adb.taps)
            o = Observation('tower_preparation', {'floor': 36, 'team_count': 5, 'auto_progress': True}, {})
            w.streak = 2
            for i in range(5):self.assertTrue(w.tower_cycle.tick(o, 1000. + i * 4))
            self.assertEqual(len(adb.taps), before, w.id)            # no start input while waiting
            t['energy_wait_until'] = time.time() - 1
            w.tower_cycle.tick(o, 2000.)
            self.assertNotIn('energy_wait_until', t)

    def test_exact_60_drop_during_a_tower_run_is_the_allowed_charge(self):
        for w, _, _ in self.each(energy_detour=True):
            w._crystal_seen = None
            self.assertFalse(w.watch_crystals(Observation('shop', {'balance': '927'}, {})))
            self.assertFalse(w.watch_crystals(Observation('purchase_confirm', {'balance': '927'}, {})))
            self.assertFalse(w.watch_crystals(Observation('shop', {'balance': '867'}, {})), w.id)
            self.assertFalse(w.paused.is_set())
            self.assertEqual(crystal_policy.tower_today(self.f.store, w.id)['count'], 1)
        # a 90 drop, or a 60 drop without a Tower run, still pauses
        for drop, enabled in ((90, True), (60, False)):
            w, _, _ = self.f.worker('account2')
            w.tower_cycle.task = {'enabled': enabled, 'mode': 'normal', 'cleared': {}}
            w._crystal_seen = None; w.paused.clear()
            w.watch_crystals(Observation('purchase_confirm', {'balance': '1000'}, {}))
            self.assertTrue(w.watch_crystals(Observation('shop', {'balance': str(1000 - drop)}, {})), (drop, enabled))


if __name__ == '__main__':unittest.main()
