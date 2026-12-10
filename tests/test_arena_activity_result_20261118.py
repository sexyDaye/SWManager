"""The Arena's second victory page belongs to every activity handoff."""
import time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import Image
import test_safety as fixture
from swmanager.vision import Recognizer,Observation
from swmanager.startup_login import screen
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]

class ArenaResultHandoff(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def worker(self,account,goal='arena'):
        w,adb,rec=self.f.worker(account);rec.profile['size']=[32,32]
        w.activity.task={'enabled':True,'id':'existing-'+account,'goal':goal,'started':time.time(),
                         'unknown_since':time.time()-300}
        w.activity.save();w.streak=2
        rec.observation=Observation('arena_match_result',{'arena_action':'arena_result_close','arena_xy':[500,480]}, {})
        return w,adb,rec

    def test_actual_result_recognized_all_accounts_and_resolutions(self):
        im=Image.open(ROOT/'qa-native/arena-activity-result-20261118/match-result.png').convert('RGB')
        for n in range(1,4):
            rec=Recognizer(ROOT/f'profiles/account{n}.json')
            for size in ((1920,1080),(1280,720),(1000,562)):
                o=rec.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'arena_match_result')
                self.assertEqual(o.facts.get('arena_action'),'arena_result_close')
                self.assertEqual(o.facts.get('arena_xy'),[500,480])
                self.assertEqual(screen(SimpleNamespace(rec=rec),im.resize(size,Image.Resampling.LANCZOS)),
                    {'state':'arena_match_result','existing_game':True})

    def test_all_destinations_close_only_result_and_keep_original_request(self):
        for n in range(1,4):
            for goal in ('arena','world_boss','tower:hard','dungeon:dragon','pause'):
                w,adb,rec=self.worker(f'account{n}-{goal}',goal)
                self.assertTrue(w.activity.tick(rec.observation,10))
                self.assertEqual(len(adb.taps),1)
                self.assertEqual(w.last_action,'arena_result_close')
                self.assertNotIn('unknown_since',w.activity.task)
                self.assertEqual(w.activity.task['id'],'existing-'+w.id)
                self.assertEqual(w.activity.task['goal'],goal)
                self.assertFalse(w.paused.is_set())
                self.assertFalse(w.store.unresolved(w.id))

    def test_known_battle_and_victory_reset_old_unknown_budget_but_real_unknown_still_stops(self):
        for state in ('arena_battle','arena_battle_off','arena_battle_paused','arena_notice',
                      'arena_server_notice','arena_victory','arena_match_result'):
            w,adb,rec=self.worker(state)
            w.arena_cycle.tick=Mock(return_value=True);w.activity.act=Mock(return_value=True)
            rec.observation=Observation(state,{'arena_xy':[500,480]}, {})
            self.assertTrue(w.activity.tick(rec.observation,10))
            self.assertNotIn('unknown_since',w.activity.task);self.assertFalse(w.paused.is_set())
        w,adb,rec=self.worker('unknown');w.activity.task.pop('unknown_since')
        o=Observation('unknown',{}, {})
        # 2026-12-10: frames arrive every few seconds; a gap over 60 s (pause/restart) starts a new count.
        for t in range(1000,1186,5):
            with patch('swmanager.activity.time.time',return_value=t):w.activity.tick(o,t-990)
        self.assertEqual(w.reason,'activity_unknown_screen');self.assertEqual(adb.taps,[])

    def test_stop_transactions_and_changed_fresh_frame_prevent_result_tap(self):
        for guard in ('paused','emergency','transaction','changed'):
            w,adb,rec=self.worker(guard);o=rec.observation
            if guard=='paused':w.paused.set()
            elif guard=='emergency':w.emergency.set()
            elif guard=='transaction':w.operation=w.store.begin(w.id,'purchase','test',90,1,90)
            else:rec.observation=Observation('dungeon_home',{'menu':'basic'}, {})
            w.activity.tick(o,10);self.assertEqual(adb.taps,[])
            if guard=='emergency':w.emergency.clear()

    def test_result_close_retries_are_bounded(self):
        w,adb,rec=self.worker('retry');w.arena_cycle.tap=Mock(return_value=True)
        for now in (10,16,22,28):w.activity.tick(rec.observation,now)
        self.assertEqual(w.arena_cycle.tap.call_count,3)
        self.assertEqual(w.reason,'activity_route_unverified')
