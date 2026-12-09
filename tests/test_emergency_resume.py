import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import test_safety as fixture
from swmanager.control import resume_worker, emergency_stop
from swmanager.vision import Observation, Recognizer
from pathlib import Path
from PIL import Image

class EmergencyResumeTests(unittest.TestCase):
    def test_explicit_resume_revokes_only_pending_pause_return(self):
        w=self.w;done=[]
        w.activity.task={'enabled':True,'id':'pending-pause','goal':'pause'}
        w.activity.callback=lambda *args:done.append(args)
        w.tower_cycle.task={'enabled':True,'stop_requested':True,'mode':'hard'}
        resume_worker(self.m,w)
        self.assertFalse(w.activity.active)
        self.assertNotIn('stop_requested',w.tower_cycle.task)
        self.assertEqual(done[0][:2],('pending-pause','cancelled'))
        self.assertEqual(self.f.adb.taps,[])
        w.activity.task={'enabled':True,'id':'other','goal':'dungeon:dragon'}
        resume_worker(self.m,w)
        self.assertTrue(w.activity.active)
    def test_return_cooldown_never_falls_through_to_dungeon_planner(self):
        w=self.w;a=w.arena_cycle;w.cfg['arena_rivals_enabled']=True;a.set_phase('return')
        w.rec.observation=Observation('arena_lobby',{},{} )
        w.tick(100);self.assertFalse(w.paused.is_set())
        w.tick(101);self.assertFalse(w.paused.is_set())
        before=len(self.f.adb.taps)
        w.tick(101.1);self.assertEqual(len(self.f.adb.taps),before)
        self.assertFalse(w.paused.is_set())
    def test_arena_auto_off_after_stop_reobserves_without_restarting_battle(self):
        w=self.w;a=w.arena_cycle;w.cfg['arena_rivals_enabled']=True
        a.set_phase('drain');a.pending_start=True;a.auto_clicked=True;a.started_at=1;a.auto_attempts=3
        emergency_stop(self.m);resume_worker(self.m,w)
        self.assertTrue(a.pending_start);self.assertTrue(a.auto_clicked)
        self.assertEqual(a.started_at,0);self.assertEqual(a.auto_attempts,0)
        o=Observation('arena_battle_off',{'arena_xy':[166,533]},{});w.rec.observation=o;w.streak=2
        a.tick(o,100);self.assertEqual(w.last_action,'arena_auto')
        w.streak=2;a.tick(o,102);self.assertEqual(len(self.f.adb.taps),1)
        w.streak=2;a.tick(o,106);self.assertEqual(len(self.f.adb.taps),2)
        w.streak=2;a.tick(o,112);self.assertEqual(len(self.f.adb.taps),3)
        w.streak=2;a.tick(o,118);self.assertTrue(w.paused.is_set())
        self.assertEqual(w.reason,'arena_auto_enable_failed')
        self.assertTrue(a.pending_start)

    def test_unconfirmed_arena_start_is_not_replayed_on_resume(self):
        w=self.w;a=w.arena_cycle;w.cfg['arena_rivals_enabled']=True
        a.set_phase('drain');a.pending_start=True
        emergency_stop(self.m);resume_worker(self.m,w)
        o=Observation('arena_preparation',{'arena_action':'arena_start','arena_xy':[867,394]}, {})
        w.rec.observation=o;w.streak=2;a.tick(o,100)
        self.assertEqual(self.f.adb.taps,[]);self.assertTrue(a.pending_start)

    def test_result_collected_while_stopped_reconciles_verified_wing_decrease(self):
        w=self.w;a=w.arena_cycle;w.cfg['arena_rivals_enabled']=True
        a.set_phase('drain');a.pending_start=True;a.prebattle_wings=1;a.reward_clicked=False
        emergency_stop(self.m);resume_worker(self.m,w)
        o=Observation('arena_rivals',{'wings':0,'arena_action':'arena_challenge','arena_xy':[800,148]}, {})
        w.rec.observation=o;w.streak=2;a.tick(o,100)
        self.assertEqual(a.phase,'return');self.assertFalse(a.pending_start)
        self.assertEqual(self.f.adb.taps,[])

    def test_victory_after_resume_rechecks_then_collects_but_never_restarts(self):
        w=self.w;a=w.arena_cycle;w.cfg['arena_rivals_enabled']=True
        a.set_phase('drain');a.pending_start=True;a.reward_clicked=True;a.last_input=1
        emergency_stop(self.m);resume_worker(self.m,w)
        o=Observation('arena_victory',{'arena_xy':[495,502]}, {})
        w.rec.observation=o;w.streak=2;a.tick(o,100)
        self.assertEqual(w.last_action,'arena_reward');self.assertTrue(a.pending_start)
        w.streak=2;a.tick(o,102);self.assertEqual(len(self.f.adb.taps),1)

    def test_advertisement_retry_budget_resets_but_purchase_ledger_does_not(self):
        w=self.w;w.promotion_since=1;w.promotion_attempts=[90,91,92]
        emergency_stop(self.m);resume_worker(self.m,w)
        self.assertIsNone(w.promotion_since);self.assertEqual(w.promotion_attempts,[])
        self.assertEqual(self.f.adb.taps,[])

    def test_reported_swc_ad_at_multiple_resolutions_and_close_required(self):
        root=Path(__file__).resolve().parents[1];r=Recognizer(root/'profiles/account2.json')
        with Image.open(root/'profiles/templates/arena/swc_offer_resume.png') as original:
            for size in [(1000,562),(1280,720),(1920,1080)]:
                o=r.recognize(original.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'dungeon_promotion');self.assertTrue(o.facts['close_verified'])
            altered=original.copy();altered.paste((0,0,0),(959,45,987,81))
            self.assertNotEqual(r.recognize(altered).state,'dungeon_promotion')
        with Image.open(root/'profiles/templates/arena/battle_off_resume.png') as original:
            for size in [(1000,562),(1280,720),(1920,1080)]:
                o=r.recognize(original.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'arena_battle_off')
                self.assertEqual(o.facts['arena_action'],'arena_auto')

    def test_selected_facility_clears_only_verified_ground_and_bounds_no_change(self):
        w=self.w;a=w.arena_cycle;w.cfg['arena_rivals_enabled']=True;a.set_phase('probe')
        o=Observation('dungeon_home',{'menu':'facility'},{});w.rec.observation=o;w.streak=2
        a.tick(o,100);self.assertEqual(self.f.adb.taps,[])
        o=Observation('dungeon_home',{'menu':'facility','deselect_xy':[296,508]},{});w.rec.observation=o
        for t in (102,104,106):
            w.streak=2;a.tick(o,t)
        w.streak=2;a.tick(o,108)
        self.assertEqual(len(self.f.adb.taps),3);self.assertEqual(w.reason,'home_menu_recovery_failed')

    def test_real_selected_mana_menu_uses_ground_not_old_building_coordinate(self):
        root=Path(__file__).resolve().parents[1];r=Recognizer(root/'profiles/account2.json')
        with Image.open(root/'profiles/templates/arena/home_mana_selected.png') as original:
            for size in [(1000,562),(1280,720),(1920,1080)]:
                o=r.recognize(original.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'dungeon_home')
                self.assertEqual(o.facts.get('deselect_xy'),[296,508])

    def test_resume_map_layout_and_moved_complete_marker(self):
        root=Path(__file__).resolve().parents[1];r=Recognizer(root/'profiles/account2.json')
        with Image.open(root/'profiles/templates/arena/world_resume.png') as original:
            for size in [(1000,562),(1280,720),(1920,1080)]:
                o=r.recognize(original.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.facts.get('arena_action'),'arena_building')
                self.assertEqual(o.facts.get('wings'),3)
        with Image.open(root/'profiles/templates/arena/home_complete_resume.png') as original:
            for size in [(1000,562),(1280,720),(1920,1080)]:
                o=r.recognize(original.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'dungeon_home');self.assertIsNotNone(o.facts.get('facility_button'))

    def test_wing_probe_leaves_unsettled_dungeon_rewards_to_the_dungeon(self):
        w=self.w;a=w.arena_cycle;w.streak=2
        o=Observation('finished',{'dungeon':'death','difficulty':'hard','energy':'280'}, {})
        w.rec.observation=o
        self.assertFalse(a.tick(o,100))
        self.assertFalse(w.device.taps)

    def test_unsettled_rewards_are_cancelled_and_preserved(self):
        w=self.w;a=w.arena_cycle;w.crystal_blocked=True
        o=Observation('dungeon_rewards_pending',{'arena_xy':[587,340]},{});w.rec.observation=o;w.streak=2
        a.tick(o,100)
        self.assertEqual(w.last_action,'cancel_unsettled_rewards')
        self.assertTrue(w.paused.is_set());self.assertEqual(w.reason,'Insufficient crystals')
        root=Path(__file__).resolve().parents[1];r=Recognizer(root/'profiles/account1.json')
        with Image.open(root/'profiles/templates/arena/unsettled_rewards.png') as original:
            for size in [(1000,562),(1280,720),(1920,1080)]:
                self.assertEqual(r.recognize(original.resize(size,Image.Resampling.LANCZOS)).state,'dungeon_rewards_pending')
        with Image.open(root/'profiles/templates/arena/energy_notice_resume.png') as original:
            for size in [(1000,562),(1280,720),(1920,1080)]:
                o=r.recognize(original.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'dungeon_energy_notice')
                self.assertEqual(o.facts['arena_action'],'close_energy_notice')
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w
        self.other,_,_=self.f.worker('a2')
        self.coordinator=SimpleNamespace(lock=threading.RLock(),emergency=threading.Event())
        self.desktop=SimpleNamespace(emergency_pressed=lambda:False)
        for w in (self.w,self.other):
            w.device.coordinator=self.coordinator;w.device.desktop=self.desktop
        self.m=SimpleNamespace(workers=[self.w,self.other],emergency=self.f.emergency,control_lock=threading.RLock())
    def test_explicit_resume_clears_both_latches_only_selected_account(self):
        emergency_stop(self.m);self.coordinator.emergency.set()
        resume_worker(self.m,self.w)
        self.assertFalse(self.m.emergency.is_set());self.assertFalse(self.coordinator.emergency.is_set())
        self.assertFalse(self.w.paused.is_set());self.assertTrue(self.other.paused.is_set())
        self.assertEqual(self.other.reason,'global_emergency_stop')
        self.assertEqual(self.f.adb.taps,[])
    def test_f8_only_latch_pauses_other_account_before_release(self):
        self.coordinator.emergency.set()
        resume_worker(self.m,self.w)
        self.assertFalse(self.coordinator.emergency.is_set());self.assertTrue(self.other.paused.is_set())
    def test_held_f8_remains_blocked(self):
        emergency_stop(self.m);self.coordinator.emergency.set()
        self.desktop.emergency_pressed=lambda:True
        with self.assertRaisesRegex(ValueError,'F8'):resume_worker(self.m,self.w)
        self.assertTrue(self.m.emergency.is_set());self.assertTrue(self.coordinator.emergency.is_set())
        self.assertTrue(self.w.paused.is_set())
    def test_unconfirmed_purchase_preserved_and_no_duplicate_input(self):
        oid=self.f.store.begin('a1','purchase','session',90,2,180)
        emergency_stop(self.m)
        with patch.object(self.w,'restore_purchase',return_value=False):
            with self.assertRaisesRegex(ValueError,'구매 결과'):resume_worker(self.m,self.w)
        self.assertEqual(self.f.store.unresolved('a1')[0][0],oid)
        self.assertTrue(self.w.paused.is_set());self.assertTrue(self.other.paused.is_set())
        self.assertEqual(self.f.adb.taps,[])
    def test_all_resume_can_release_each_account_and_stop_again(self):
        emergency_stop(self.m)
        for w in self.m.workers:resume_worker(self.m,w)
        self.assertTrue(all(not w.paused.is_set() for w in self.m.workers))
        emergency_stop(self.m)
        self.assertTrue(self.m.emergency.is_set());self.assertTrue(all(w.paused.is_set() for w in self.m.workers))
    def test_closing_manager_cannot_resume(self):
        emergency_stop(self.m);self.w.stop.set()
        with self.assertRaisesRegex(ValueError,'종료'):resume_worker(self.m,self.w)
        self.assertTrue(self.m.emergency.is_set())
    def test_adb_backend_without_mouse_coordinator(self):
        del self.w.device.coordinator;del self.other.device.coordinator
        emergency_stop(self.m);resume_worker(self.m,self.w)
        self.assertFalse(self.w.paused.is_set());self.assertTrue(self.other.paused.is_set())
