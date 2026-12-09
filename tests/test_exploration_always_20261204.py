"""User 2026-12-04 14:0x: "응 낮에 탐색 끝나도 번충해서 해야해 / 탐색은 무조건이라고 생각하면 돼".

Any exploration restart may buy IV (500 energy / 150 crystals) when the 8-hour cost is not covered, without a
request; one purchase per restart, at most 3 per account per Korean day, off only by manager-config
``exploration_crystal_restart: false``. Every other crystal path stays off. No real purchase is made here:
the fixture's fake device only records taps.
"""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from swmanager import crystal_policy
from swmanager.vision import Observation
import test_safety as fixture
import test_crystal_guard_20261124 as guard

ACCOUNTS = ('account1', 'account2', 'account3')
SHOP = {'product': 'IV', 'gain': 500, 'price': 150, 'balance': 900, 'energy': 120, 'xy': [500, 300]}
DIALOG = {'price': 150, 'gain': 500, 'balance': 900, 'energy': 120, 'xy': [586, 400]}


class Always(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def account(self, account_id):
        w, _, rec = self.f.worker(account_id)
        w.account['exploration'] = {'target': 'chaos5', 'recharge_enabled': False}   # live config: off
        return w, rec

    def frame(self, w, rec, state, facts=None, now=0):
        rec.observation = Observation(state, facts or {}, {})
        w.tick(now); w.tick(now + .1)

    def restart(self, w):
        c = w.exploration_cycle; c.begin(); c.task.update(verified_raid_cost=450, phase='charge_check'); c.save()
        w.streak = 2; return c

    def test_short_energy_buys_one_iv_without_a_request_all_accounts(self):
        for account in ACCOUNTS:
            w, rec = self.account(account); c = self.restart(w)
            self.assertFalse(crystal_policy.allowed(w.cfg))                    # the global rule stays off
            self.assertIsNone(c.pending_request())
            self.frame(w, rec, 'exploration_shop', SHOP, 1)
            self.assertEqual(w.last_action, 'select_exploration_product_iv', account)
            self.frame(w, rec, 'exploration_purchase', DIALOG, 3)
            self.assertEqual(w.last_action, 'confirm_exploration_purchase', account)
            d = crystal_policy.exploration_today(w.store, w.id)
            self.assertEqual(d['count'], 1); self.assertTrue(c.task.get('iv_bought'))
            self.assertFalse(c.crystals_ok())                                  # one purchase per restart

    def test_covered_cost_never_buys(self):
        w, rec = self.account('account2'); c = self.restart(w)
        self.frame(w, rec, 'exploration_shop', dict(SHOP, energy=460), 1)
        self.assertEqual(w.last_action, 'close_exploration_shop')
        self.assertEqual(c.task['phase'], 'choose_raid')
        self.assertEqual(crystal_policy.exploration_today(w.store, w.id)['count'], 0)

    def test_eight_hour_start_is_pressed_below_cost_to_reach_the_shop(self):
        for account in ACCOUNTS:
            w, rec = self.account(account)
            rec.profile['size'] = [1000, 562]; c = w.exploration_cycle; c.begin(); w.streak = 2
            c.task['verified_restart_target'] = True; w.last_energy = '210'
            o = Observation('exploration_duration', {'hours': 8, 'cost': 450, 'xy': [410, 416], 'eight_xy': [672, 303],
                                                     'close_xy': [591, 416], 'eight_selected': True}, {})
            rec.observation = o; c.tick(o, 100)
            self.assertEqual(w.last_action, 'start_exploration_eight_hours', account)

    def test_daily_limit_and_config_off_wait_for_natural_energy(self):
        w, rec = self.account('account3'); c = self.restart(w)
        w.store.flag(w.id, crystal_policy.EXPLORATION_DAILY_FLAG, {'day': crystal_policy.kst_day(), 'count': 3})
        self.frame(w, rec, 'exploration_shop', SHOP, 1)
        self.assertEqual(w.last_action, 'close_exploration_shop')
        self.assertEqual(c.task['wait_reason'], 'crystal_spending_disabled')
        w, rec = self.account('account1'); c = self.restart(w)
        w.cfg['exploration_crystal_restart'] = False; self.addCleanup(w.cfg.pop, 'exploration_crystal_restart', None)
        self.frame(w, rec, 'exploration_shop', SHOP, 1)
        self.assertEqual(w.last_action, 'close_exploration_shop')

    def test_yesterdays_count_does_not_limit_today(self):
        w, _ = self.account('account2')
        w.store.flag(w.id, crystal_policy.EXPLORATION_DAILY_FLAG, {'day': '2026-12-03', 'count': 3})
        self.assertTrue(crystal_policy.exploration_restart_ok(w.cfg, w.store, w.id))
        with patch('swmanager.crystal_policy.kst_day', return_value='2026-12-03'):
            self.assertFalse(crystal_policy.exploration_restart_ok(w.cfg, w.store, w.id))

    def test_request_purchase_uses_the_grant_and_counts_once(self):
        w, rec = self.account('account2'); c = w.exploration_cycle
        c.request('r1', lambda *a: None, source='game_start')
        c.begin(); c.task.update(verified_raid_cost=450, phase='charge_check', request_id='r1'); c.save(); w.streak = 2
        self.frame(w, rec, 'exploration_shop', SHOP, 1)
        self.frame(w, rec, 'exploration_purchase', DIALOG, 3)
        self.assertEqual(w.last_action, 'confirm_exploration_purchase')
        self.assertFalse(crystal_policy.granted(w.store, w.id, 'exploration', 'r1'))
        self.assertEqual(crystal_policy.exploration_today(w.store, w.id)['count'], 1)

    def test_other_crystal_paths_stay_off(self):
        w, _ = self.account('account1')
        self.assertFalse(w.crystal_spending_allowed())                     # dungeon / Ameria / channel charge
        self.assertFalse(w.ameria_authorized())
        self.assertTrue(w.crystal_blocked)                                 # energy hold route stays on


class DropGuard(unittest.TestCase):
    """The 150 drop right after an exploration IV confirm is that purchase (once); anything else still pauses."""
    def store(self, daily):
        flags = {crystal_policy.EXPLORATION_DAILY_FLAG: daily}
        return SimpleNamespace(flag=lambda acc, key, *v: flags.__setitem__(key, v[0]) if v else flags.get(key))

    def run_drop(self, store, before, after):
        w = guard.worker(); w.store = store
        w.watch_crystals(Observation('shop', {'balance': str(before)}, {}))
        w.watch_crystals(Observation('purchase_done', {}, {}))
        return w, w.watch_crystals(Observation('shop', {'balance': str(after)}, {}))

    def test_restart_purchase_explains_150_once(self):
        store = self.store({'day': crystal_policy.kst_day(), 'count': 1, 'last_at': time.time()})
        w, paused = self.run_drop(store, 833, 683)
        self.assertFalse(paused); self.assertEqual(w.reasons, [])
        self.assertTrue(self.run_drop(store, 683, 533)[1])                 # a second drop is not explained

    def test_other_drops_still_pause(self):
        now = {'day': crystal_policy.kst_day(), 'count': 1, 'last_at': time.time()}
        self.assertTrue(self.run_drop(self.store(now), 833, 803)[1])       # 30 is not the IV price
        old = dict(now, last_at=time.time() - 600)
        self.assertTrue(self.run_drop(self.store(old), 833, 683)[1])       # too long after the confirm
        self.assertTrue(self.run_drop(self.store({}), 833, 683)[1])


if __name__ == '__main__':
    unittest.main()
