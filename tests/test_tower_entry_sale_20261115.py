import unittest
from unittest.mock import Mock
import test_safety
from swmanager.vision import Observation

class EntrySale(unittest.TestCase):
    def setUp(self):
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.w=self.f.w
    def test_request_from_finished_owns_sale_then_closes_without_restart(self):
        w=self.w;w.state='finished';w.dimension_cycle.task={'enabled':True,'phase':'running'}
        w.start_remote('entry','tower:hard',lambda *a:None)
        self.assertTrue(w.tower_cycle.task['entry_pending']);self.assertFalse(w.activity.active)
        w.dimension_cycle.tick=Mock(return_value=True)
        o=Observation('finished',{'energy':147,'dungeon':'dragon','difficulty':'hard','repeat_defeated':'true'},{})
        w.rec.observation=o;w._tick(10.);w._tick(12.)
        w.dimension_cycle.tick.assert_not_called();self.assertEqual(w.last_action,'open_sell')
        w.expected={'finished_no_sale'};w.streak=2
        w.tower_cycle.tick(o,20.)
        self.assertEqual(w.last_action,'tower_fold_dungeon')
        self.assertEqual(w.tower_cycle.task['mode'],'hard')
        self.assertFalse(w.tower_cycle.task['inflight'])
    def test_persisted_entry_retires_old_automatic_dimension_route(self):
        w=self.w
        w.tower_cycle.task={'enabled':True,'target':'hard','mode':'hard','phase':'reconcile',
                           'entry_pending':True,'stop_requested':True}
        w.activity.task={'enabled':True,'dimension_auto':True,'goal':'dimension:inferath'}
        o=Observation('finished',{'energy':147},{});w.rec.observation=o;w.streak=2
        w.tower_cycle.tick(o,10.)
        self.assertFalse(w.activity.active)
        self.assertNotIn('stop_requested',w.tower_cycle.task)
        self.assertEqual(w.tower_cycle.task['service'],'settling')
