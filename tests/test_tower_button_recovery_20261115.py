import unittest
from unittest.mock import Mock
import test_safety
from swmanager.vision import Observation
class ButtonRecovery(unittest.TestCase):
    def setUp(self):
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.w=self.f.w
    def test_dashboard_request_uses_direct_entry(self):
        w=self.w;w.state='finished'
        w.activity.request('button','tower:hard',lambda *a:None)
        self.assertFalse(w.activity.active);self.assertTrue(w.tower_cycle.task['entry_pending'])
        self.assertEqual(w.tower_cycle.task['mode'],'hard')
    def test_stale_settling_at_home_does_not_start_default_dungeon(self):
        w=self.w
        w.tower_cycle.task={'enabled':True,'mode':'hard','target':'hard','entry_pending':True,'service':'settling'}
        w.dimension_cycle.task={'enabled':True,'phase':'running'};w.dimension_cycle.tick=Mock(return_value=True)
        w.rec.observation=Observation('dungeon_home',{'menu':'basic'}, {})
        w._tick(10.);w._tick(12.)
        self.assertEqual(w.last_action,'tower_open_world')
        self.assertNotIn('service',w.tower_cycle.task);self.assertIsNone(w.remote_ticket)
        w.dimension_cycle.tick.assert_not_called()
