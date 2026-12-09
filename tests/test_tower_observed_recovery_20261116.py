import unittest
import test_safety
from swmanager.vision import Observation

class ObservedRecovery(unittest.TestCase):
    def test_stale_entry_recovers_observed_combat_and_victory_all_accounts(self):
        for account in ('account1','account2','account3'):
            for state in ('tower_battle','tower_result'):
                with self.subTest(account=account,state=state):
                    f=test_safety.SafetyTests();f.setUp()
                    try:
                        w,_,_=f.worker(account);c=w.tower_cycle
                        c.task={'enabled':True,'target':'both','mode':'hard','verified_mode':'hard',
                            'phase':'enter','inflight':False,'current_floor':51,'batch_start':51,
                            'batch_end':60,'cleared':{'hard':50}}
                        facts={'floor':51} if state=='tower_battle' else {'mode':'hard','cleared_floor':60,'trial_title_verified':True}
                        o=Observation(state,facts,{})
                        w.streak=1;c.reconcile(o,10)
                        if state=='tower_battle':
                            c.tick(o,10);self.assertFalse(w.paused.is_set())
                        w.streak=2;c.reconcile(o,12)
                        self.assertTrue(c.task['inflight'])
                        self.assertEqual(c.task['phase'],'battle' if state=='tower_battle' else 'result')
                        self.assertEqual(c.task['current_floor'],51 if state=='tower_battle' else 60)
                    finally:f.doCleanups()
