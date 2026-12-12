"""2026-12-12 13:44 옥절 (user "옥절 룬정리해도 계속 저러네"): a rune-full Inferas result sold its runes, then the
result came back read as dimension_finished. The sale waited for 'sold' (transition_timeout), the record stayed
'sale to confirm' for 3 h and a state reset kept it (reset_kept_unresolved_operation). All accounts."""
import unittest
from unittest.mock import patch

import test_safety as fixture
from swmanager.vision import Observation

ACCOUNTS = ('account1', 'account2', 'account3')
DIM = {'region': 'inferath', 'stage': 5, 'complete_verified': False, 'energy_shortage_verified': False,
       'retry_verified': True, 'select_xy': [133, 485], 'again_xy': [300, 485]}


class DimensionResultSale(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def run_sale(self, account):
        w, adb, rec = self.f.worker(account)
        owned = []
        def owner_tick(o, now, **k):
            # The rune-full result arms the rune-storage owner; it yields to the audited sale and takes the
            # result screen back once the sale is settled (stubbed: not under test here).
            if o.state == 'dimension_finished' and not w.expected and not w.operation:
                owned.append(o.state); return True
            return False
        w.activity.tick = owner_tick
        w.dimension_cycle.tick = owner_tick
        def screen(state, facts, now):
            rec.observation = Observation(state, facts, {'verified': True}); w.tick(now); w.tick(now + .1)
        screen('finished', {'rune_full': 'true', 'energy': '20'}, 0)
        screen('sell_select', {'targets': '1'}, 1)
        screen('sell_confirm', {'sale_confirmed': True}, 2)
        op = w.operation
        screen('sale_warning', {'warning_confirmed': 'true'}, 3)
        screen('dimension_finished', dict(DIM), 4)
        return w, op, screen, owned

    def test_sale_verified_on_the_inferas_result_all_accounts(self):
        for account in ACCOUNTS:
            w, op, screen, owned = self.run_sale(account)
            self.assertEqual((w.last_action, w.expected), ('open_sell', {'verify_sale_selection'}), account)
            screen('sell_select', {'targets': '0'}, 5)
            self.assertEqual(w.last_action, 'cancel_sell', account)
            self.assertIsNone(w.operation, account)
            self.assertEqual(self.f.store.db.execute('select status from operations where id=?', (op,)).fetchone()[0],
                             'confirmed', account)
            screen('dimension_finished', dict(DIM), 6)
            screen('dimension_finished', dict(DIM), 60)
            self.assertIsNone(w.expected, account)
            self.assertFalse(w.paused.is_set(), (account, w.reason))
            self.assertTrue(owned, account)

    def test_selection_still_full_is_not_confirmed(self):
        w, op, screen, owned = self.run_sale('account2')
        screen('sell_select', {'targets': '1'}, 7)
        self.assertTrue(w.paused.is_set())
        self.assertIn('sale_result_uncertain', w.reason)


class ResetRetiresScreenlessSale(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def uncertain(self, account, state):
        w, adb, rec = self.f.worker(account)
        oid = self.f.store.begin(w.id, 'sale', 'p')
        self.f.store.finish(oid, 'uncertain')
        w.operation = oid
        rec.observation = Observation(state, {}, {'verified': True})
        return w, oid

    def test_reset_in_the_village_retires_the_sale_and_resumes(self):
        from swmanager.state_reset import reset_worker
        for account in ACCOUNTS:
            w, oid = self.uncertain(account, 'dungeon_home')
            with patch('swmanager.state_reset.start_home', lambda w: None):
                reset_worker(w)
            self.assertEqual(self.f.store.unresolved(w.id), [], account)
            self.assertEqual(self.f.store.db.execute('select status from operations where id=?', (oid,)).fetchone()[0],
                             'unverified', account)
            self.assertFalse(w.paused.is_set(), account)

    def test_reset_on_a_sale_screen_keeps_it(self):
        from swmanager.state_reset import reset_worker
        w, oid = self.uncertain('account2', 'sell_select')
        reset_worker(w)
        self.assertTrue(self.f.store.unresolved(w.id))
        self.assertEqual(w.reason, 'reset_kept_unresolved_operation')


if __name__ == '__main__':
    unittest.main()
