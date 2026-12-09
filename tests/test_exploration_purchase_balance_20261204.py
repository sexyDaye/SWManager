"""2026-12-04 09:59·10:06 옥절: the owner '탐색 8시간 시작' request reached the IV purchase dialog twice and
cancelled both times because the dimmed dialog did not re-read the crystal balance (1,185) that the shop
screen had just read. The dialog now uses the shop reading of the same task (<= 30 s); every other check
(the one-time grant, price/gain, product selection) stays (design 06 2026-12-04 10:1x).

No real input: the fixture's fake device only records taps.
"""
import time
import unittest

from swmanager import crystal_policy
from swmanager.vision import Observation
import test_safety as fixture

SHOP = {'product': 'IV', 'gain': 500, 'price': 150, 'balance': 1185, 'energy': 17, 'xy': [830, 389]}
DIALOG = {'price': 150, 'gain': 500, 'product': 'IV', 'energy': 17, 'xy': [414, 344]}   # no 'balance'


class DialogBalance(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        self.w.account['exploration'] = {'target': 'chaos5', 'recharge_enabled': False}
        self.c = self.w.exploration_cycle

    def frame(self, state, facts=None, now=0):
        self.f.rec.observation = Observation(state, facts or {}, {})
        self.w.tick(now); self.w.tick(now + .1)

    def start(self):
        self.c.request('r1', lambda *a: None)
        self.c.begin(); self.c.task.update(verified_raid_cost=450, phase='charge_check', request_id='r1')

    def test_dialog_without_balance_uses_the_shop_reading(self):
        self.start()
        self.frame('exploration_shop', SHOP, 1)
        self.assertEqual(self.w.last_action, 'select_exploration_product_iv')
        self.assertEqual(self.c.task['shop_balance'], 1185)
        self.frame('exploration_purchase', DIALOG, 3)
        self.assertEqual(self.w.last_action, 'confirm_exploration_purchase')
        self.assertFalse(crystal_policy.granted(self.w.store, self.w.id, 'exploration', 'r1'))   # used once

    def test_stale_shop_reading_still_cancels(self):
        self.start()
        self.frame('exploration_shop', SHOP, 1)
        self.c.task['shop_balance_at'] = time.time() - 31; self.c.save()
        self.frame('exploration_purchase', DIALOG, 3)
        self.assertEqual(self.w.last_action, 'cancel_exploration_purchase')

    def test_low_shop_balance_never_buys(self):
        self.start()
        self.c.task.update(product_verified=True, shop_balance=149, shop_balance_at=time.time()); self.c.save()
        self.frame('exploration_purchase', DIALOG, 3)
        self.assertEqual(self.w.last_action, 'cancel_exploration_purchase')

    def test_without_grant_the_shop_reading_does_not_buy(self):
        self.w.cfg['exploration_crystal_restart'] = False   # 12-04 14:0x standing permission off: grant only
        self.addCleanup(self.w.cfg.pop, 'exploration_crystal_restart', None)
        self.start()
        self.frame('exploration_shop', SHOP, 1)
        crystal_policy.consume(self.w.store, self.w.id, 'r1')
        self.frame('exploration_purchase', DIALOG, 3)
        self.assertEqual(self.w.last_action, 'cancel_exploration_purchase')

    def test_dialog_own_reading_wins(self):
        self.start()
        self.frame('exploration_shop', SHOP, 1)
        self.frame('exploration_purchase', dict(DIALOG, balance=100), 3)   # dialog says too few
        self.assertEqual(self.w.last_action, 'cancel_exploration_purchase')


if __name__ == '__main__':
    unittest.main()
