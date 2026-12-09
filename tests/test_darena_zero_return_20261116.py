import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from pathlib import Path
from swmanager.vision import Observation
import test_safety as fixture

class ZeroReturn(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def step(self,w,rec,state,facts,now):
        o=Observation(state,facts,{});rec.observation=o;w.streak=2
        return w.dimension_arena.tick(o,now)
    def test_new_request_retires_automatic_dungeon_ticket_and_transition(self):
        for a in ('account1','account2','account3'):
            w,adb,rec=self.f.worker(a);old=Mock()
            w.remote_ticket={'id':'initial-'+a,'initial':True,'action':'dungeon:death','phase':'requested','callback':old}
            w.expected={'dungeon_home'};w.deadline=-1
            w.dimension_arena.request('batch-'+a,Mock())
            self.assertIsNone(w.remote_ticket);self.assertIsNone(w.expected)
            self.assertEqual(old.call_args.args[1],'cancelled');self.assertFalse(adb.taps)
    def test_zero_return_owns_world_map_until_actual_home_and_reports_no_battle(self):
        for a in ('account1','account2','account3'):
            w,adb,rec=self.f.worker(a);done=Mock();c=w.dimension_arena
            c.request('zero-'+a,done)
            self.step(w,rec,'darena_lobby',{'darena_wings':0},10)
            self.assertEqual(c.task['phase'],'return');self.assertEqual(w.last_action,'darena_back')
            self.assertTrue(self.step(w,rec,'dungeon_map',{'world_return_xy':[948,520]},12))
            self.assertEqual(w.last_action,'darena_return_home');self.assertFalse(done.called)
            self.step(w,rec,'dungeon_home',{'menu':'basic'},14)
            self.assertFalse(c.active);self.assertEqual(done.call_args.args[1],'succeeded')
            self.assertIn('날개 0개 확인 · 전투 없이 복귀',done.call_args.args[2])
            self.assertFalse(w.paused.is_set());self.assertFalse(c.task.get('in_battle'))
    def test_unread_counter_is_not_zero_and_changed_fresh_frame_blocks_completion(self):
        w,adb,rec=self.f.worker('all');c=w.dimension_arena;c.request('fresh',Mock())
        self.step(w,rec,'darena_lobby',{'darena_wings':None},10)
        self.assertNotEqual(c.task['phase'],'return');self.assertFalse(adb.taps)
        rec.darena=SimpleNamespace()
        o=Observation('darena_lobby',{'darena_wings':0},{})
        rec.observation=Observation('darena_lobby',{'darena_wings':1},{});w.streak=2;c.tick(o,12)
        self.assertNotEqual(c.task['phase'],'return');self.assertFalse(adb.taps)
        rec.observation=o;w.streak=2;c.tick(o,14)
        self.assertEqual(c.task['phase'],'return');self.assertTrue(Path(c.task['zero_wings_capture']).exists())
