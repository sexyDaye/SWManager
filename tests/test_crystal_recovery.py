import unittest
import time
from unittest.mock import patch
from swmanager.vision import Observation
from swmanager.engine import Worker
import test_safety as fixture
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule

class CrystalRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w
    def test_insufficient_shop_closes_and_blocks_repeat_navigation(self):
        self.f.screen('shop',{'product':'III','gain':300,'price':90,'energy':98,'balance':85})
        self.assertEqual(self.w.last_action,'close_shop');self.assertTrue(self.w.crystal_blocked)
        self.assertEqual(self.f.store.unresolved('a1'),[])
        self.f.screen('running',{'energy':98},1)
        for now in (2,3,60,120):self.f.screen('running',{'energy':90},now)
        self.assertEqual(len(self.f.adb.taps),1)
        self.assertEqual(len(self.f.notifier.messages),1)
        self.assertTrue(self.w.status()['crystal_blocked'])
    def test_manual_energy_restore_does_not_clear_crystal_block(self):
        self.w.block_crystal_recharge()
        self.w.pause('Insufficient crystals');self.w.next_recovery_check=1
        self.f.rec.observation=Observation('running',{'energy':624},{})
        self.w.tick(1);self.w.tick(2)
        self.assertFalse(self.w.paused.is_set());self.assertEqual(self.w.last_energy,624)
        self.assertTrue(self.w.crystal_blocked);self.assertEqual(self.f.adb.taps,[])
    def test_block_survives_new_worker_and_known_restock_can_clear_it(self):
        self.w.block_crystal_recharge()
        w=Worker(self.w.account,self.f.cfg,self.f.adb,self.f.rec,self.f.store,self.f.notifier,self.f.emergency,'persistent-session')
        self.assertTrue(w.crystal_blocked)
        facts={'energy':98,'balance':90,'product':'III','gain':300,'price':90}
        self.f.rec.observation=Observation('shop',facts,{})
        w.tick(1);w.tick(2)
        self.assertFalse(w.crystal_blocked);self.assertEqual(w.last_action,'select_product')
        self.assertFalse(self.f.store.flag('a1','crystal_blocked'))
    def test_all_pause_reasons_observe_each_minute_without_resume_or_input(self):
        for reason in ('user_pause','global_emergency_stop','macro_test','worker_error:RuntimeError','sale_result_uncertain'):
            with self.subTest(reason=reason):
                self.w.paused.clear();self.w.pause(reason);self.w.next_recovery_check=60;self.w.recovery_streak=0
                self.f.rec.observation=Observation('running',{'energy':606},{})
                self.w.last_seen=None
                self.w.tick(59);self.assertIsNone(self.w.last_seen)
                self.w.tick(60);self.assertIsNotNone(self.w.last_seen)
                self.assertEqual(self.w.last_energy,606);self.assertTrue(self.w.paused.is_set())
                self.assertEqual(self.w.next_recovery_check,120)
                self.assertEqual(self.f.adb.taps,[])
    def test_emergency_keeps_latch_and_refreshes_telemetry(self):
        self.w.pause('global_emergency_stop');self.f.emergency.set();self.w.next_recovery_check=1
        self.f.rec.observation=Observation('running',{'energy':606},{})
        self.w.tick(1)
        self.assertEqual(self.w.last_energy,606);self.assertTrue(self.w.paused.is_set());self.assertTrue(self.f.emergency.is_set())
    def test_zero_energy_required_does_not_reopen_shop(self):
        self.w.block_crystal_recharge()
        with self.assertRaisesRegex(ValueError,'Insufficient crystals'):
            self.w.plan(Observation('energy_required',{},{}))
        self.assertEqual(self.f.adb.taps,[])
    def test_uncertain_purchase_blocks_shop_close(self):
        oid=self.f.store.begin('a1','purchase','session',90,2,180);self.w.operation=oid
        with self.assertRaisesRegex(ValueError,'Insufficient crystals'):
            self.w.plan(Observation('shop',{'energy':98,'balance':21,'product':'III','gain':300,'price':90},{}))
        self.assertEqual(self.f.store.unresolved('a1')[0][0],oid);self.assertEqual(self.f.adb.taps,[])
    def test_old_insufficient_pause_can_close_shop_after_verification(self):
        self.w.pause('Insufficient crystals');self.w.next_recovery_check=1
        self.f.rec.observation=Observation('shop',{'energy':98,'balance':21,'product':'III','gain':300,'price':90},{})
        self.w.tick(1);self.w.tick(2)
        self.assertFalse(self.w.paused.is_set())
        self.w.tick(3);self.w.tick(4)
        self.assertEqual(self.w.last_action,'close_shop');self.assertEqual(len(self.f.adb.taps),1)

    def test_startup_probe_closes_shop_and_clears_restored_funds_without_buying(self):
        self.w.block_crystal_recharge()
        w=Worker(self.w.account,self.f.cfg,self.f.adb,self.f.rec,self.f.store,self.f.notifier,self.f.emergency,'persistent-session')
        self.f.rec.observation=Observation('running',{'energy':1119},{})
        w.tick(0);w.tick(.1)
        self.assertEqual(w.last_action,'open_charge');self.assertTrue(w.balance_probe_active)
        self.f.rec.observation=Observation('charge_method',{},{});w.tick(1);w.tick(1.1)
        self.f.rec.observation=Observation('shop',{'energy':1119,'balance':1000,'product':'III','gain':300,'price':90},{})
        w.tick(2);w.tick(2.1)
        self.assertEqual(w.last_action,'close_shop');self.assertFalse(w.crystal_blocked)
        self.assertEqual(self.f.store.unresolved('a1'),[])
    def test_shortage_reprobe_is_rate_limited_and_never_buys(self):
        self.w.block_crystal_recharge()
        with patch('swmanager.engine.time.time',return_value=self.w.next_balance_probe+1):
            self.assertEqual(self.w.plan(Observation('running',{'energy':98},{}))[0],'open_charge')
        self.f.screen('shop',{'energy':98,'balance':21,'product':'III','gain':300,'price':90},1)
        self.assertEqual(self.w.last_action,'close_shop')
        self.assertIsNone(self.w.plan(Observation('running',{'energy':98},{})))
        self.assertEqual(self.f.store.unresolved('a1'),[])
    def test_paired_fresh_shop_frames_can_clear_block(self):
        self.w.block_crystal_recharge();self.w.cfg['paired_frame_confirmation']=True
        self.f.rec.observation=Observation('shop',{'energy':1119,'balance':1000,'product':'III','gain':300,'price':90},{})
        self.w.tick(1)
        self.assertFalse(self.w.crystal_blocked);self.assertEqual(self.w.last_action,'close_shop')
