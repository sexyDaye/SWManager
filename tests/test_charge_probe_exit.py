import unittest
from swmanager.vision import Observation
import test_safety as fixture

class ChargeProbeExitTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.w.remote_ticket=None
    def test_enough_energy_closes_automatic_probe_without_balance_or_purchase(self):
        w=self.w;w.crystal_blocked=True;w.balance_probe_active=True
        w.rec.observation=Observation('shop',{'energy':'644','product':'III','gain':'300','price':'90'}, {})
        w.tick(0);w.tick(.1)
        self.assertEqual(w.last_action,'close_shop');self.assertFalse(w.paused.is_set())
        self.assertTrue(w.crystal_blocked);self.assertIsNone(w.operation)
    def test_manual_purchase_and_low_energy_still_require_balance(self):
        w=self.w
        for energy,remote in [('99',None),('644',{'action':'purchase','phase':'requested','expires':100,'id':'x','callback':lambda *a:None})]:
            w.remote_ticket=remote;w.numeric_wait_since=None;w.paused.clear();w.expected=None
            w.rec.observation=Observation('shop',{'energy':energy,'product':'III','gain':'300','price':'90'}, {})
            w.tick(0);w.tick(20)
            self.assertTrue(w.paused.is_set());self.assertIn('balance',w.reason)
        self.assertEqual(self.f.adb.taps,[])
    def test_paused_balance_read_can_recover_for_nonpurchase_exit(self):
        w=self.w;w.pause('Missing numeric evidence: balance');w.next_recovery_check=0
        w.rec.observation=Observation('shop',{'energy':'644'}, {})
        w.check_recovery(0);w.check_recovery(1)
        self.assertFalse(w.paused.is_set());self.assertEqual(self.f.adb.taps,[])
