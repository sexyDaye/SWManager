"""User rule 2026-11-18: crystals are never spent; 100+ red energy at home runs Inferas.

Every case runs for account1/account2/account3 with the default config (no
``crystal_spending_enabled``). Nothing here re-enables the policy.
"""
import time
import unittest
from unittest.mock import Mock, patch

import test_safety as safety
from swmanager import blessing_mode, crystal_policy
from swmanager.channel_menu import account_branch, actions
from swmanager.vision import Observation
from swmanager.world_boss import day

ACCOUNTS = ('account1', 'account2', 'account3')
SHOP = {'product': 'III', 'gain': 300, 'price': 90, 'balance': 9999, 'energy': 7}


class Base(unittest.TestCase):
    def setUp(self):
        self.f = safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.assertFalse(crystal_policy.allowed(self.f.cfg))

    def each(self):
        out = []
        for account in ACCOUNTS:
            w, adb, rec = self.f.worker(account)
            # Auto recharge stays "enabled" in the account here on purpose:
            # the global policy must win over any per-account setting.
            self.assertTrue(w.account['recharge']['enabled'])
            out.append((w, adb, rec))
        return out

    def screen(self, w, rec, state, facts=None, now=0):
        rec.observation = Observation(state, dict(facts or {}), {'verified': True})
        w.tick(now); w.tick(now + .1)


class Policy(Base):
    def test_only_explicit_true_in_manager_config_allows_spending(self):
        for cfg in (None, {}, {'crystal_spending_enabled': False}, {'crystal_spending_enabled': 'true'},
                    {'crystal_spending_enabled': 1}):
            self.assertFalse(crystal_policy.allowed(cfg), cfg)
        self.assertTrue(crystal_policy.allowed({'crystal_spending_enabled': True}))

    def test_every_account_is_blocked_without_balance_probe_or_shortage_alert(self):
        for w, _, _ in self.each():
            self.assertTrue(w.crystal_blocked)
            self.assertTrue(self.f.store.flag(w.id, 'crystal_blocked'))
            self.assertFalse(w.balance_probe_due)
            before = len(self.f.notifier.messages)
            w.block_crystal_recharge()
            self.assertEqual(len(self.f.notifier.messages), before)
            w.confirm_crystal_balance({'balance': '99999'})
            self.assertTrue(w.crystal_blocked)

    def test_check_charge_refuses_even_a_verified_product(self):
        for w, _, _ in self.each():
            with self.assertRaisesRegex(ValueError, 'crystal_spending_disabled'):
                w.check_charge(dict(SHOP))
            self.assertFalse(w.ameria_authorized()); self.assertFalse(w.tower_charge_authorized())
            w._ameria_positive_at = time.monotonic()
            self.assertFalse(w.ameria_authorized())


class DungeonShop(Base):
    def test_shop_closes_unbought_and_enters_energy_hold(self):
        for w, adb, rec in self.each():
            self.assertEqual(w.plan(Observation('energy_required', {}, {}))[0], 'open_charge')
            self.screen(w, rec, 'shop', SHOP)
            self.assertEqual(w.last_action, 'close_shop')
            self.assertEqual(self.f.store.usage(w.id, 'persistent-session'), (0, 0))
            self.assertEqual(self.f.store.unresolved(w.id), [])
            self.assertEqual(w.arena_cycle.energy_hold['reason'], 'crystal_spending_disabled')
            self.assertTrue(self.f.store.flag(w.id, 'energy_notice_return'))

    def test_purchase_prompt_is_cancelled(self):
        for w, _, _ in self.each():
            self.assertEqual(w.plan(Observation('purchase_confirm', dict(SHOP), {})), ('cancel_purchase', {'shop'}))
            self.assertIsNone(w.baseline)

    def test_low_energy_running_and_finished_never_open_the_shop(self):
        for w, _, _ in self.each():
            self.assertIsNone(w.plan(Observation('running', {'energy': '10'}, {})))
            action = w.plan(Observation('finished', {'energy_shortage': 'true', 'energy': '10'}, {}))
            self.assertEqual(action, ('open_sell', {'sell_select'}))

    def test_channel_repeat_request_does_not_buy(self):
        for w, _, _ in self.each():
            w.remote_ticket = {'id': 'r', 'action': 'dungeon:giant', 'channel_repeat': True}
            self.assertFalse(w.channel_repeat_charge(Observation('energy_required', {}, {})))


class RemoteAndModes(Base):
    def test_kakao_lightning_charge_is_refused_and_not_offered(self):
        for n in ('1', '2', '3'):
            menu = account_branch(n, '충전', self.f.cfg)
            texts = [a['messageText'] for a in actions(menu)]
            self.assertNotIn(f'{n}번 번개충전', texts)
            self.assertIn('크리스탈 사용 안 함', str(menu))
        for w, _, _ in self.each():
            with self.assertRaisesRegex(ValueError, '크리스탈 사용 안 함'):
                w.start_remote('cid-' + w.id, 'purchase', lambda *a: None)

    def test_ameria_blessing_charge_mode_is_refused(self):
        for w, _, _ in self.each():
            for target in ('dragon', 'giant', 'death'):
                with self.assertRaisesRegex(ValueError, '크리스탈 사용 안 함'):
                    blessing_mode.start(w, target, 'cid', lambda *a: None)
            self.assertFalse(blessing_mode.consuming(w))

    def test_exploration_shop_leaves_without_buying(self):
        # 2026-12-04 14:0x: exploration restarts may buy IV unless manager-config turns it off.
        self.f.cfg['exploration_crystal_restart'] = False
        self.addCleanup(self.f.cfg.pop, 'exploration_crystal_restart', None)
        for w, _, rec in self.each():
            rec.profile['size'] = [1000, 562]; c = w.exploration_cycle; c.begin(); w.streak = 2
            o = Observation('exploration_shop', {'xy': [830, 389], 'product': 'IV', 'gain': 500, 'price': 150,
                                                 'energy': 22, 'balance': 9999}, {})
            rec.observation = o; c.tick(o, 100)
            self.assertEqual(w.last_action, 'close_exploration_shop', w.id)
            self.assertEqual(c.task['wait_reason'], 'crystal_spending_disabled')
            self.assertEqual(self.f.store.usage(w.id, 'exploration:' + c.task['id']), (0, 0))

    def test_exploration_purchase_prompt_is_cancelled(self):
        for w, _, rec in self.each():
            rec.profile['size'] = [1000, 562]; c = w.exploration_cycle; c.begin(); w.streak = 2
            o = Observation('exploration_purchase', {'xy': [414, 344], 'product': 'IV', 'gain': 500, 'price': 150,
                                                     'energy': 22, 'balance': 9999}, {})
            rec.observation = o; c.tick(o, 100)
            self.assertEqual(w.last_action, 'cancel_exploration_purchase', w.id)
            self.assertFalse(c.task.get('operation'))
            self.assertEqual(self.f.store.unresolved(w.id), [])

    def test_world_boss_keeps_remaining_runs_instead_of_buying(self):
        for w, _, _ in self.each():
            b = w.world_boss; w.rec.profile['size'] = [32, 32]
            w.arena_cycle.tap = Mock(return_value=True); w.streak = 2
            b.task = {'enabled': True, 'id': 'boss-' + w.id, 'day': day(), 'phase': 'entry', 'played': 1, 'started': time.time()}
            b.save(); b.attempts = {}; b.last_input = -1e9
            for now, (state, facts) in enumerate([
                    ('wb_shortage', {'shop_xy': [406, 348], 'close_xy': [742, 157]}),
                    ('wb_shop', {'energy': 0, 'balance': 9999, 'product': 'I', 'gain': 100, 'price': 30,
                                 'product_xy': [385, 390], 'close_xy': [970, 57]})]):
                o = Observation(state, facts, {}); w.rec.observation = o; w.rec.changed = None; w.streak = 2
                b.tick(o, 200 + 3 * now)
            self.assertTrue(b.task['funds_wait']); self.assertTrue(b.task['crystal_disabled'])
            names = [call.args[1] for call in w.arena_cycle.tap.call_args_list]
            self.assertNotIn('world_boss_select_product', names); self.assertNotIn('world_boss_confirm_purchase', names)
            self.assertFalse(self.f.store.unresolved(w.id))


class RedEnergyInferas(Base):
    def home(self, w, red, phase):
        blessing_mode.save(w, {'enabled': True, 'target': 'death', 'phase': phase})
        w.store.flag(w.id, 'dungeon', 'death')   # the saved dungeon, as on the live accounts
        w.arena_cycle.tick = Mock(return_value=False); w.exploration_cycle.tick = Mock(return_value=False)
        w.rec.observation = Observation('dungeon_home', {'menu': 'basic', 'energy': 10, 'wings': 0, 'red_energy': red}, {})
        requests = []
        def request(cid, goal, callback):
            requests.append(goal); w.activity.task = {'enabled': True, 'goal': goal, 'id': cid}
        with patch.object(w.activity, 'request', side_effect=request):
            for now in (10, 12, 14):
                try: w._tick(now)
                except ValueError: pass   # home planning without a start condition; only the request matters
        return requests

    def test_completed_blessing_home_with_100_red_energy_starts_inferas(self):
        for w, _, _ in self.each():
            self.assertIn('dimension:inferath', self.home(w, 100, 'completed'))

    def test_below_100_or_consuming_blessing_does_not_start(self):
        for w, _, _ in self.each():
            self.assertNotIn('dimension:inferath', self.home(w, 99, 'completed'))
        for w, _, _ in self.each():
            self.assertNotIn('dimension:inferath', self.home(w, 400, 'running'))


if __name__ == '__main__':
    unittest.main()
