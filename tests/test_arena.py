from unittest.mock import patch
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer,Observation
import test_safety as fixture
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule
ROOT=Path(__file__).resolve().parents[1]

class ArenaTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.w.cfg['arena_rivals_enabled']=True
        self.a=self.w.arena_cycle;self.w.streak=2

    def frame(self,state,wings=None,action='arena_world',xy=None):
        f={'arena_action':action,'arena_xy':xy or [200,100]}
        if wings is not None:f['wings']=wings
        return Observation(state,f,{})

    def step(self,o,t):
        self.w.streak=2;self.w.rec.observation=o
        return self.a.tick(o,t)

    def test_real_anchors_and_ratio_at_multiple_sizes(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        for source,count in [('home_wings9',9),('home_wings10',10),('rivals9',9),('rivals6',6),('lobby10',10)]:
            for size in ((1012,570),(1280,720),(1920,1080)):
                im=Image.open(ROOT/'profiles/templates/arena'/f'{source}.png').convert('RGB').resize(size,Image.Resampling.LANCZOS)
                self.assertEqual(r.arena.facts(im).get('wings'),count,(source,size))
        for source in ('preparation','preparation_banner','home_repeat_active','battle_auto_off','battle_auto_off_banner','battle_auto_off_variant','victory','entry_choice','entry_choice_account1','world','world_account1','package_offer','package_offer2','package_offer_account1','package_offer2_account1','energy_notice','energy_result','other_energy_notice','dimension_world'):
            im=Image.open(ROOT/'profiles/templates/arena'/f'{source}.png').convert('RGB')
            for size in (im.size,(1280,720),(1920,1080)):
                self.assertTrue(r.arena.facts(im.resize(size,Image.Resampling.LANCZOS)),(source,size))
        im=Image.open(ROOT/'profiles/templates/arena/rivals9.png').convert('RGB').resize((1000,562))
        im.paste((0,0,0),(340,123,401,174))
        # A changing NPC portrait/name is not a navigation control. The modal
        # title, selected rival tab, close control and ready button still prove it.
        self.assertEqual(r.arena.facts(im).get('state'),'arena_rivals')
        self.assertTrue(r.arena.facts(im).get('rival_ready'))
        for source in ('home_complete','home_running','home_complete_account1'):
            im=Image.open(ROOT/'profiles/templates/arena'/f'{source}.png').convert('RGB')
            for size in ((1012,570),(1280,720),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'dungeon_home');self.assertIsNotNone(o.facts.get('facility_button'),(source,size))
        im=Image.open(ROOT/'profiles/templates/arena/home_complete.png').convert('RGB').resize((1000,562))
        im.paste((0,0,0),(670,160,708,193))
        self.assertIsNone(r.arena.facts(im).get('facility_button'))

    def test_dim_live_rival_wings_and_missing_ratio(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        raw=Image.open(ROOT/'profiles/templates/arena/rivals_wings3_live.png').convert('RGB')
        for size in (raw.size,(1000,562),(1280,720)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'arena_rivals');self.assertEqual(o.facts.get('wings'),3)
        im=raw.resize((1000,562),Image.Resampling.LANCZOS);im.paste((0,0,0),(45,525,125,555))
        self.assertNotIn('wings',r.recognize(im).facts)

    def test_live_swc_ad_only_dismisses_registered_overlay(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        raw=Image.open(ROOT/'profiles/templates/arena/swc_offer_live_20261016.png').convert('RGB')
        for size in (raw.size,(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'dungeon_promotion');self.assertTrue(o.facts.get('close_verified'))
        im=raw.resize((1000,562),Image.Resampling.LANCZOS);im.paste((0,0,0),(955,42,990,83))
        self.assertNotEqual(r.recognize(im).state,'dungeon_promotion')

    def test_live_auto_off_requires_arena_crystal_and_play_controls(self):
        r=Recognizer(ROOT/'profiles/account1.json')
        raw=Image.open(ROOT/'profiles/templates/arena/battle_auto_off_live_20261016.png').convert('RGB')
        for size in (raw.size,(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'arena_battle_off');self.assertEqual(o.facts['arena_xy'],[183,528])
        for box in ((925,10,965,70),(155,500,210,552)):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS);im.paste((0,0,0),box)
            self.assertNotEqual(r.recognize(im).state,'arena_battle_off')

    def test_completed_facility_marker_after_zero_wings(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        o=r.recognize(Image.open(ROOT/'profiles/templates/arena/home_complete_live_20261016.png').convert('RGB'))
        self.assertEqual(o.state,'dungeon_home');self.assertEqual(o.facts.get('wings'),0)
        self.assertTrue(o.facts.get('dungeon_complete'))
        self.assertLessEqual(max(abs(a-b) for a,b in zip(o.facts['facility_button'],[562,151])),3)

    def test_live_completed_return_facility_at_multiple_sizes(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        raw=Image.open(ROOT/'profiles/templates/arena/home_complete_return_20261016.png').convert('RGB')
        for size in (raw.size,(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'dungeon_home')
            point=o.facts.get('facility_button');self.assertIsNotNone(point)
            # Stable lower-stone anchor has a slightly different centre after
            # resampling; every point remains inside this same facility.
            self.assertLessEqual(max(abs(a-b) for a,b in zip(point,[562,153])),3)
            from swmanager.dungeons import transition
            self.w.remote_ticket={'action':'dungeon:dragon','phase':'requested','initial':True}
            self.assertEqual(transition(self.w,o)[0],'select_battle_facility')
        im=raw.resize((1000,562),Image.Resampling.LANCZOS);im.paste((0,0,0),(520,110,600,175))
        # Removing the progress badge must not invent completion. The idle
        # building can still be opened when two independent stone parts match.
        # 2026-12-06: the idle-facility scan is time-boxed and resumes on the next frame (live: consecutive frames).
        for _ in range(8):
            idle=r.recognize(im)
            if idle.facts.get('idle_facility_verified'):break
        self.assertFalse(idle.facts.get('dungeon_complete'))
        self.assertTrue(idle.facts.get('idle_facility_verified'))
        x,y=idle.facts['facility_button'];self.assertTrue(530<=x<=585 and 190<=y<=240)
        im.paste((0,0,0),(470,180,650,260))
        self.assertIsNone(r.recognize(im).facts.get('facility_button'))

    def test_below_five_waits_and_five_starts_then_drains_to_zero(self):
        for count in (0,1,4):
            self.a.next_probe=0
            self.step(self.frame('arena_home_basic',count),0)
            self.assertEqual(self.a.phase,'');self.assertEqual(self.f.adb.taps,[])
        self.a.next_probe=0
        self.step(self.frame('arena_home_basic',5),0)
        self.assertEqual(self.a.phase,'drain');self.assertEqual(len(self.f.adb.taps),1)
        self.step(self.frame('arena_rivals',4,'arena_challenge'),2)
        self.assertEqual(len(self.f.adb.taps),2)
        self.step(self.frame('arena_rivals',1,'arena_challenge'),4)
        self.assertEqual(len(self.f.adb.taps),3)
        self.step(self.frame('arena_rivals',0),6)
        self.assertEqual(self.a.phase,'return');self.assertEqual(len(self.f.adb.taps),3)

    def test_live_probe_world_variant(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        raw=Image.open(ROOT/'profiles/templates/arena/world_live_20261016.png').convert('RGB')
        for size in (raw.size,(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.facts.get('arena_action'),'arena_building')
        im=raw.resize((1000,562),Image.Resampling.LANCZOS);im.paste((0,0,0),(35,180,175,235))
        self.assertNotEqual(r.recognize(im).facts.get('arena_action'),'arena_building')

    def test_obscured_home_wings_use_verified_navigation_then_read_rivals(self):
        self.a.set_phase('probe')
        self.step(self.frame('arena_home_basic',None,'arena_world'),0)
        self.assertEqual(self.w.last_action,'arena_world')
        self.step(self.frame('arena_rivals',None,'arena_challenge'),2)
        self.assertEqual(len(self.f.adb.taps),1)
        self.step(self.frame('arena_rivals',6,'arena_challenge'),4)
        self.assertEqual(self.a.phase,'drain');self.assertEqual(self.w.last_action,'arena_challenge')

    def test_complete_dungeon_preempts_probe_then_resumes_probe_after_restart(self):
        self.a.set_phase('probe')
        o=Observation('dungeon_home',{'arena_layout':'arena_home_basic','dungeon_complete':True,'facility_button':[814,221]}, {})
        self.assertFalse(self.step(o,10));self.assertEqual(self.a.phase,'')
        self.assertTrue(self.w.store.flag(self.w.id,'arena_probe_after_service'))
        self.assertEqual(self.f.adb.taps,[])
        self.step(Observation('running',{},{}),12)
        self.assertEqual(self.a.phase,'probe');self.assertEqual(self.w.last_action,'arena_peek')
        self.assertFalse(self.w.store.flag(self.w.id,'arena_probe_after_service'))

    def test_fresh_full_wings_do_not_wait_for_background_probe(self):
        self.a.next_probe=1000
        self.step(self.frame('arena_home_basic',0),10)
        self.assertEqual(self.a.phase,'');self.assertEqual(self.f.adb.taps,[])
        self.step(self.frame('arena_home_basic',10),12)
        self.assertEqual(self.a.phase,'drain');self.assertEqual(len(self.f.adb.taps),1)

    def test_start_auto_reward_are_not_repeated(self):
        self.a.set_phase('drain')
        self.step(self.frame('arena_rivals',9,'arena_challenge'),0)
        self.step(self.frame('arena_preparation',action='arena_start'),2)
        self.step(self.frame('arena_preparation',action='arena_start'),4)
        self.assertEqual(len(self.f.adb.taps),2)
        self.step(self.frame('arena_battle_off',action='arena_auto'),6)
        self.step(self.frame('arena_battle_off',action='arena_auto'),8)
        self.assertEqual(len(self.f.adb.taps),3)
        self.step(self.frame('arena_victory',action='arena_reward'),10)
        self.step(self.frame('arena_victory',action='arena_reward'),12)
        self.assertEqual(len(self.f.adb.taps),4)
        self.step(self.frame('arena_rivals',8,'arena_challenge'),14)
        self.assertEqual(len(self.f.adb.taps),5);self.assertFalse(self.a.pending_start)

    def test_unknown_warning_absence_and_independent_ads(self):
        self.a.set_phase('drain')
        self.step(self.frame('arena_offer0',action='close_promotion'),0)
        self.step(self.frame('arena_offer1',action='close_promotion'),2)
        self.step(Observation('unknown',{},{}),4)
        self.assertEqual(self.a.phase,'drain');self.assertEqual(len(self.f.adb.taps),2)
        # No notice is required before a verified preparation can start.
        self.step(self.frame('arena_preparation',action='arena_start'),6)
        self.assertTrue(self.a.pending_start)
        f={'today_checked':False,'today_xy':[100,200],'close_xy':[200,200]}
        self.step(Observation('arena_notice',f,{}),8)
        self.assertEqual(self.w.last_action,'arena_notice_today')
        f={**f,'today_checked':True}
        self.step(Observation('arena_notice',f,{}),10)
        self.assertEqual(self.w.last_action,'arena_notice_close')

    def test_stops_freshness_audits_and_user_command_priority(self):
        self.a.set_phase('drain');o=self.frame('arena_rivals',9,'arena_challenge')
        for flag in (self.w.paused,self.w.emergency,self.w.stop):
            flag.set();self.step(o,2);flag.clear()
        self.assertEqual(self.f.adb.taps,[])
        self.w.rec.observation=Observation('unknown',{},{});self.w.streak=2
        self.a.tick(o,4);self.assertEqual(self.f.adb.taps,[])
        self.w.remote_ticket={'action':'dungeon:giant'}
        self.step(o,6);self.assertEqual(self.f.adb.taps,[])
        self.w.remote_ticket=None;self.w.operation='uncertain-sale'
        self.step(o,8);self.assertEqual(self.f.adb.taps,[])

    def test_probe_minimum_interval_and_finished_return(self):
        self.w.store.flag(self.w.id,'dungeon','dragon')
        self.step(Observation('running',{},{}),100)
        self.assertEqual(self.a.phase,'probe');self.assertEqual(len(self.f.adb.taps),1)
        self.step(self.frame('arena_home_basic',0),102)
        self.assertEqual(self.a.phase,'')
        self.step(Observation('running',{},{}),110)
        self.assertEqual(len(self.f.adb.taps),1)
        self.a.set_phase('return')
        self.assertFalse(self.step(Observation('finished',{},{}),112))
        self.assertEqual(self.a.phase,'');self.assertIsNone(self.w.expected)

    def test_manual_pause_survives_manager_restart(self):
        self.w.pause('user_pause')
        w,_,_=self.f.worker(self.w.id)
        self.assertTrue(w.paused.is_set());self.assertEqual(w.reason,'user_pause')
        w.resume();self.assertFalse(w.store.flag(w.id,'manual_pause'))

    def test_blocked_charge_does_not_reopen_empty_sale_forever(self):
        w=self.w;w.cfg['arena_rivals_enabled']=False
        w.crystal_blocked=True;w.balance_probe_due=False;w.next_balance_probe=1e20
        w.expected={'finished_no_sale'};w.deadline=100
        w.rec.observation=Observation('finished',{'energy':'27','energy_shortage':'true'},{})
        w.tick(0);w.tick(.1)
        self.assertEqual(w.last_action,'restart')

    def test_interrupted_start_and_auto_state_survive_restart(self):
        self.a.set_phase('drain');self.a.prebattle_wings=9
        self.step(self.frame('arena_preparation',action='arena_start'),0)
        w,adb,rec=self.f.worker(self.w.id);w.cfg['arena_rivals_enabled']=True;w.streak=2
        self.assertTrue(w.arena_cycle.pending_start)
        rec.observation=self.frame('arena_preparation',action='arena_start')
        w.arena_cycle.tick(rec.observation,2)
        self.assertEqual(adb.taps,[])
        self.assertEqual(w.arena_cycle.prebattle_wings,9)

    def test_explicit_arena_keeps_the_running_dungeon(self):
        # User 2026-11-12: the Arena button no longer switches to Dragon.
        w=self.w;w.store.flag(w.id,'dungeon','giant');w.store.flag(w.id,'arena_return_dragon',True)
        self.a.request={'returning':True,'expires':1000,'callback':lambda *a:None,'id':'explicit-arena','resume':'giant'}
        self.a.set_phase('return')
        self.assertFalse(self.step(Observation('finished',{},{}),100))
        self.assertIsNone(w.remote_ticket)
        self.assertFalse(w.store.flag(w.id,'arena_return_dragon'))

    def test_automatic_wing_probe_preserves_selected_giant_background(self):
        w=self.w;w.store.flag(w.id,'dungeon','giant');w.store.flag(w.id,'arena_return_dragon',True)
        self.a.request=None
        self.a.return_dragon(100)
        self.assertIsNone(w.remote_ticket)
        self.assertFalse(w.store.flag(w.id,'arena_return_dragon'))

    def test_energy_notice_returns_without_shop_or_mail_or_purchase(self):
        w=self.w;w.crystal_blocked=True;w.rec.profile['size']=[32,32]
        w.rec.profile['actions']['close_map_list']=[4,5]
        self.step(self.frame('dungeon_energy_notice',action='close_energy_notice',xy=[740,154]),0)
        self.assertTrue(w.store.flag(w.id,'energy_notice_return'))
        self.step(Observation('dungeon_list',{},{}),2)
        self.assertEqual(w.last_action,'close_map_list')
        self.step(Observation('dungeon_world',{},{}),4)
        self.assertEqual(w.last_action,'close_repeat_world')
        self.step(Observation('finished',{},{}),6)
        # 2026-11-09: no funds -> energy hold (Arena drain continues), not a pause.
        self.assertFalse(w.paused.is_set());self.assertTrue(w.store.flag(w.id,'energy_hold'))
        self.assertEqual(w.store.unresolved(w.id),[])
        self.assertFalse(w.store.flag(w.id,'energy_notice_return'))

    def test_automatic_death_reentry_waits_in_village_after_energy_notice(self):
        w = self.w
        w.remote_ticket = {'action':'dungeon:death','phase':'selected','initial':True,'expires':300}
        self.step(self.frame('dungeon_energy_notice',action='close_energy_notice',xy=[740,154]),0)
        self.assertEqual(w.remote_ticket['phase'], 'energy_wait')
        self.step(Observation('dungeon_home',{'energy':0},{}),2)
        self.step(Observation('dungeon_home',{'energy':8},{}),4)
        self.assertEqual(len(self.f.adb.taps), 1)
        self.step(Observation('dungeon_home',{'energy':9},{}),6)
        self.assertEqual(w.remote_ticket['phase'], 'requested')
        self.assertEqual(w.remote_ticket['action'], 'dungeon:death')

    def test_kakao_repeat_waits_for_observed_energy_without_checking_crystals(self):
        w = self.w
        w.crystal_blocked = True
        w.remote_ticket = {'action':'dungeon:dragon','phase':'selected','channel_repeat':True,'expires':300}
        self.step(self.frame('dungeon_energy_notice',action='close_energy_notice',xy=[740,154]),0)
        self.assertEqual(w.remote_ticket['phase'], 'energy_wait')
        for now, energy in ((2,3),(4,None),(6,8)):
            self.step(Observation('dungeon_home',{'energy':energy,'balance':0},{}),now)
            self.assertEqual(w.remote_ticket['phase'], 'energy_wait')
        self.step(Observation('dungeon_home',{'energy':9,'balance':0},{}),8)
        self.assertEqual(w.remote_ticket['phase'], 'requested')
        self.assertFalse(w.paused.is_set())
        self.assertEqual(len(self.f.adb.taps), 1)

    def test_no_input_guard_can_retry_but_uncertain_start_cannot(self):
        from swmanager.engine import WindowsInputError
        from unittest.mock import patch
        self.a.set_phase('drain')
        o=self.frame('arena_preparation',action='arena_start')
        with patch.object(self.f.adb,'tap',side_effect=WindowsInputError('windows_user_active')):
            with self.assertRaises(WindowsInputError):self.step(o,0)
        self.assertFalse(self.a.pending_start)
        with patch.object(self.f.adb,'tap',side_effect=WindowsInputError('windows_click_uncertain')):
            with self.assertRaises(WindowsInputError):self.step(o,2)
        self.assertTrue(self.a.pending_start)
        self.step(o,4);self.assertEqual(self.f.adb.taps,[])

if __name__=='__main__':unittest.main()
