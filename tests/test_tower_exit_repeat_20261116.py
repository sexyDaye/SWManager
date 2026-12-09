import unittest
from unittest.mock import Mock,patch
import test_safety
from swmanager.vision import Observation

class TowerExitRepeat(unittest.TestCase):
    def test_lingering_close_cannot_hit_underlying_map_all_accounts(self):
        for account in ('account1','account2','account3'):
            with self.subTest(account=account):
                f=test_safety.SafetyTests();f.setUp()
                try:
                    w,d,r=f.worker(account);a=w.arena_cycle
                    o=Observation('tower_map',{'mode':'hard'},{});r.observation=o
                    a.input_ready=Mock(return_value=True);w.streak=2
                    with patch('swmanager.arena.time.monotonic',return_value=100.):
                        self.assertTrue(a.tap(o,'tower_close_map',[876,55],100.))
                    for stamp in (100.43,101.5,102.9):
                        w.streak=2
                        with patch('swmanager.arena.time.monotonic',return_value=stamp):
                            self.assertFalse(a.tap(o,'tower_close_map',[876,55],stamp))
                    self.assertEqual(len(d.taps),1)
                    # A real next-screen back control remains available.
                    next_o=Observation('dungeon_map',{'tower_back_xy':[948,520]},{});r.observation=next_o;w.streak=2
                    with patch('swmanager.arena.time.monotonic',return_value=101.6):
                        self.assertTrue(a.tap(next_o,'return_home_map',[948,520],101.6))
                    self.assertEqual(len(d.taps),2)
                finally:f.doCleanups()
