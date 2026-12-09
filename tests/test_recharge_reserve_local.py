"""Latest user rule: do not buy energy below 2,000 crystals, including confirmation."""
import json,unittest
from pathlib import Path
from swmanager.vision import Observation
import test_safety as fixture
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule

ROOT=Path(__file__).resolve().parents[1]

class RechargeReserveTests(unittest.TestCase):
    def setUp(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups);self.f=f;self.w=f.w
        self.w.cfg['recharge_min_crystals']=2000
        self.facts={'energy':99,'balance':2000,'product':'III','gain':300,'price':90}

    def test_1999_closes_shop_without_product_selection_or_purchase(self):
        f={**self.facts,'balance':1999}
        self.assertEqual(self.w.plan(Observation('shop',f,{}))[0],'close_shop')
        self.assertTrue(self.w.crystal_blocked);self.assertFalse(self.f.store.unresolved(self.w.id))

    def test_exact_2000_and_99_energy_allow_the_exact_300_for_90_product(self):
        self.w.check_charge(self.facts)
        self.assertEqual(self.w.plan(Observation('shop',self.facts,{}))[0],'select_product')
        self.assertEqual(self.w.baseline,{'balance':2000,'energy':99})

    def test_energy_100_prevents_purchase_even_when_crystals_are_sufficient(self):
        with self.assertRaisesRegex(ValueError,'Energy is 100'):self.w.check_charge({**self.facts,'energy':100})
        self.assertEqual(self.w.plan(Observation('shop',{**self.facts,'energy':100},{}))[0],'close_shop')

    def test_confirmation_rechecks_current_or_verified_baseline_balance(self):
        self.w.baseline={'balance':1999,'energy':99}
        no_balance={k:v for k,v in self.facts.items() if k!='balance'}
        with self.assertRaisesRegex(ValueError,'Insufficient crystals'):self.w.check_charge(no_balance,verify_balance=False)
        self.w.baseline['balance']=2000
        self.w.check_charge(no_balance,verify_balance=False)
        with self.assertRaisesRegex(ValueError,'Insufficient crystals'):
            self.w.check_charge({**no_balance,'balance':1999},verify_balance=False)

    def test_wrong_product_gain_or_cost_never_passes(self):
        for change in [{'product':'II'},{'gain':100},{'price':30}]:
            with self.assertRaisesRegex(ValueError,'Unverified recharge product'):self.w.check_charge({**self.facts,**change})

    def test_balance_recovery_uses_2000_instead_of_the_product_price(self):
        self.w.block_crystal_recharge();self.w.confirm_crystal_balance({'balance':1999})
        self.assertTrue(self.w.crystal_blocked)
        self.w.confirm_crystal_balance({'balance':2000});self.assertFalse(self.w.crystal_blocked)

    def test_mumu_backend_cannot_bypass_floor_by_lowering_config_value(self):
        self.w.cfg.update(input_backend='mumu_direct',recharge_min_crystals=90)
        with self.assertRaisesRegex(ValueError,'Insufficient crystals'):self.w.check_charge({**self.facts,'balance':1999})

    def test_remote_purchase_also_respects_the_minimum(self):
        self.w.remote_ticket={'action':'purchase','phase':'requested'}
        with self.assertRaisesRegex(ValueError,'Insufficient crystals'):self.w.check_charge({**self.facts,'balance':1999})

    def test_channel_repeat_recharge_is_scoped_to_the_verified_dungeon_and_300_for_90(self):
        w=self.w
        w.account['recharge']['enabled']=False
        w.set_channel_repeat_batch('explicit-kakao','death')
        self.assertEqual(w.plan(Observation('finished',{'dungeon':'death','difficulty':'hard',
            'energy':'5','energy_shortage':True},{}))[0],'open_charge')
        self.assertFalse(w.channel_repeat_charge(Observation('running',{'dungeon':'dragon','difficulty':'hard'},{})))
        w.channel_charge_route=True
        self.assertEqual(w.plan(Observation('shop',{**self.facts,'balance':180},{}))[0],'close_shop')
        self.assertFalse(w.crystal_blocked)
        self.assertEqual(w.plan(Observation('shop',{**self.facts,'balance':210},{}))[0],'select_product')
        self.assertEqual(w.baseline,{'balance':210,'energy':99})
        with self.assertRaisesRegex(ValueError,'Unverified recharge product'):
            w.check_charge({**self.facts,'balance':210,'gain':500,'price':150,'product':'IV'})
        w.channel_charge_route=False
        self.assertEqual(w.recharge_floor(),2000)

    def test_deployed_settings_enable_account2_and_restore_all_account1_menus(self):
        cfg=json.loads((ROOT/'manager-config.json').read_text(encoding='utf8'))
        accounts={a['id']:a for a in cfg['accounts']}
        self.assertEqual(accounts['account1']['activity_mode'],'normal')
        self.assertEqual(cfg['recharge_min_crystals'],2000)
        # User rule 2026-11-18: crystals are never spent. The deployed config says so
        # explicitly and every account's own recharge switches are off too.
        self.assertIs(cfg.get('crystal_spending_enabled'),False)
        for account in ('account1','account2','account3'):
            self.assertFalse(accounts[account]['recharge']['enabled'],account)
            self.assertFalse(accounts[account]['exploration']['recharge_enabled'],account)

if __name__=='__main__':unittest.main()
