from unittest.mock import patch
import time,unittest
from swmanager import blessing_mode as b
from swmanager.dungeons import transition
from swmanager.vision import Observation
import test_safety as fixture

class NormalResume(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def test_energy_resume_boundary_and_existing_target_for_every_account(self):
        for account in ('account1','account2','account3'):
            for target in ('death','dragon','giant'):
                for energy in (49,50,140):
                    w,_,_=self.f.worker(account+target+str(energy))
                    b.save(w,{'enabled':True,'phase':'completed','target':target,'remaining':0})
                    w.remote_ticket={'id':'initial','initial':True,'action':'dungeon:'+target,'phase':'requested','expires':1e12,'callback':lambda *a:None}
                    o=Observation('restart',{'dungeon':target,'difficulty':'hard','repeat':'30','energy':energy},{})
                    self.assertEqual(transition(w,o)[0],'cancel_preparation' if energy<50 else 'start')
                    self.assertEqual(b.task(w)['phase'],'completed')
                    self.assertFalse(w.activity.active)
    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_completed_mode_never_keeps_the_special_low_balance_refill_permission(self):
        for account in ('account1','account2','account3'):
            w,_,_=self.f.worker(account);w.cfg['recharge_min_crystals']=2000
            b.save(w,{'enabled':True,'phase':'completed','target':'death','remaining':0})
            w._ameria_positive_at=None
            self.assertEqual(w.recharge_floor(),2000)
            facts={'energy':10,'balance':1067,'product':'III','gain':300,'price':90}
            with self.assertRaisesRegex(ValueError,'Insufficient crystals'):w.check_charge(facts)
            w.check_charge(dict(facts,balance=2100))
    def test_completed_preparation_uses_only_recent_verified_energy(self):
        w=self.f.w;b.save(w,{'enabled':True,'phase':'completed','target':'death'})
        o=Observation('restart',{'dungeon':'death','repeat':'30','difficulty':'hard'}, {})
        w.last_energy=140;w.energy_seen=time.time()
        self.assertFalse(w.hold_blocks_restart(o))
        w.last_energy=49;self.assertTrue(w.hold_blocks_restart(o))
        w.last_energy=140;w.energy_seen=time.time()-61;self.assertTrue(w.hold_blocks_restart(o))
