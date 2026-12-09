import time
import unittest
from unittest.mock import Mock
import test_safety
from swmanager.vision import Observation

class TowerExploration(unittest.TestCase):
    def test_foreground_effects_never_expire_background_exploration_all_accounts(self):
        for account in ('account1','account2','account3'):
            with self.subTest(account=account):
                fixture=test_safety.SafetyTests();fixture.setUp()
                try:
                    w,device,rec=fixture.worker(account)
                    w.tower_cycle.task={'enabled':True,'mode':'hard','verified_mode':'hard',
                        'target':'hard','phase':'battle','inflight':True,'current_floor':30,
                        'batch_start':21,'batch_end':30}
                    w.exploration_cycle.task={'enabled':True,'phase':'claim','unknown_since':time.time()-600}
                    w.exploration_cycle.tick=Mock(return_value=True)
                    rec.observation=Observation('unknown',{}, {})
                    w._tick(10.);w._tick(12.)
                    w.exploration_cycle.tick.assert_not_called()
                    self.assertNotIn('unknown_since',w.exploration_cycle.task)
                    self.assertFalse(w.paused.is_set())
                    self.assertEqual(device.taps,[])
                finally:fixture.doCleanups()

    def test_without_tower_exploration_still_owns_unknown(self):
        fixture=test_safety.SafetyTests();fixture.setUp()
        try:
            w=fixture.w;w.exploration_cycle.task={'enabled':True,'phase':'claim'}
            w.exploration_cycle.tick=Mock(return_value=True)
            w.rec.observation=Observation('unknown',{}, {})
            w._tick(10.)
            w.exploration_cycle.tick.assert_called_once()
        finally:fixture.doCleanups()
