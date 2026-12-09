import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from swmanager.vision import Recognizer, Observation
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]

class ArenaMapRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.w.cfg.update(arena_rivals_enabled=True,auto_initial_dragon=True)
        self.a=self.w.arena_cycle;self.w.streak=2

    def step(self,o,now=20):
        self.w.rec.observation=o;self.w.streak=2
        return self.a.tick(o,now)

    def test_actual_map_multiple_sizes_and_independent_anchors(self):
        raw=Image.open(ROOT/'profiles/templates/arena/world_events_20261017.png').convert('RGB')
        r=Recognizer(ROOT/'profiles/account2.json')
        for size in (raw.size,(1000,562),(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'dungeon_map',size)
            self.assertEqual(o.facts.get('wings'),4,size)
            self.assertEqual(o.facts.get('arena_action'),'arena_building')
            self.assertIn('world_return_xy',o.facts)
        for box in ([40,175,175,240],[345,205,453,270],[900,480,995,560]):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS);im.paste((0,0,0),box)
            self.assertFalse(r.arena.facts(im).get('state','').startswith('arena_world'),box)

    def test_panned_world_returns_home_without_guessing_arena_position(self):
        raw=Image.open(ROOT/'qa-native/focus-retry-20261023/panned-world.png').convert('RGB')
        r=Recognizer(ROOT/'profiles/account2.json')
        for size in ((1000,562),(1137,640),(1280,720)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'dungeon_map')
            self.assertEqual(o.facts['arena_action'],'arena_return_home')
            self.assertEqual(o.facts['arena_xy'],[948,521])
        for box in ([304,206,385,241],[446,265,572,299],[915,495,980,547]):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS);im.paste((0,0,0),box)
            self.assertNotEqual(r.arena.facts(im).get('state'),'arena_world_panned')

    def test_actual_arena_choice_requires_both_titles_and_arena_emblem(self):
        raw=Image.open(ROOT/'profiles/templates/arena/choice_live_20261017.png').convert('RGB')
        r=Recognizer(ROOT/'profiles/account2.json')
        for size in (raw.size,(1000,562),(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'arena_choice',size)
            self.assertEqual(o.facts['arena_action'],'arena_choose')
            self.assertEqual(o.facts['arena_xy'],[332,260])
        for box in ([295,130,376,165],[600,130,714,165],[292,267,382,354]):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS);im.paste((0,0,0),box)
            self.assertNotEqual(r.recognize(im).state,'arena_choice',box)

    def test_server_notice_is_specific_and_does_not_depend_on_remaining_days(self):
        raw=Image.open(ROOT/'profiles/templates/arena/server_notice_live_20261017.png').convert('RGB')
        r=Recognizer(ROOT/'profiles/account2.json')
        for size in (raw.size,(1000,562),(1280,720),(1920,1080)):
            self.assertEqual(r.recognize(raw.resize(size,Image.Resampling.LANCZOS)).state,'arena_server_notice')
        im=raw.resize((1000,562),Image.Resampling.LANCZOS)
        im.paste((75,45,24),(501,202,523,234))
        self.assertEqual(r.recognize(im).state,'arena_server_notice')
        shifted=raw.resize((1000,562),Image.Resampling.LANCZOS)
        prefix=shifted.crop((333,202,500,234));suffix=shifted.crop((525,202,672,234))
        shifted.paste((75,45,24),(320,200,688,237))
        shifted.paste(prefix,(323,202));shifted.paste(suffix,(535,202))
        self.assertEqual(r.recognize(shifted).state,'arena_server_notice')
        for box in ([330,200,501,236],[524,200,675,236],[462,318,540,359]):
            damaged=raw.resize((1000,562),Image.Resampling.LANCZOS);damaged.paste((0,0,0),box)
            self.assertNotEqual(r.recognize(damaged).state,'arena_server_notice')

    def test_server_notice_close_is_bounded_and_unresolved_operation_blocks_it(self):
        self.a.set_phase('drain')
        o=Observation('arena_server_notice',{'arena_action':'arena_server_notice_close','arena_xy':[500,340]}, {})
        self.w.operation='unverified-sale';self.step(o);self.assertEqual(self.f.adb.taps,[])
        self.w.operation=None
        for now in (20,22,24):self.step(o,now)
        self.assertEqual(len(self.f.adb.taps),3)
        self.step(o,26);self.assertEqual(len(self.f.adb.taps),3)
        self.assertEqual(self.w.reason,'arena_notice_close_unverified')

    def test_rival_rows_choose_ready_button_and_all_cooldowns_have_no_action(self):
        raw=Image.open(ROOT/'profiles/templates/arena/rivals_live_20261017.png').convert('RGB')
        r=Recognizer(ROOT/'profiles/account2.json')
        for size in (raw.size,(1000,562),(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'arena_rivals');self.assertEqual(o.facts.get('wings'),5)
            self.assertTrue(o.facts.get('rival_ready'))
        base=raw.resize((1000,562),Image.Resampling.LANCZOS)
        waiting=Image.open(ROOT/'profiles/templates/arena/rival_wait_word.png').convert('RGB')
        ready=Image.open(ROOT/'profiles/templates/arena/rival_ready_word.png').convert('RGB')
        base.paste((210,169,87),(756,116,858,182));base.paste(waiting,(768,135))
        f=r.arena.rival_buttons(base)
        self.assertIs(f['rival_ready'],False);self.assertIsNone(f['arena_action'])
        for row in range(5):
            im=base.copy();im.paste((210,169,87),(756,116+82*row,858,182+82*row))
            im.paste(ready,(780,148+82*row))
            f=r.arena.rival_buttons(im)
            self.assertTrue(f['rival_ready']);self.assertEqual(f['arena_action'],'arena_challenge')
            self.assertLessEqual(abs(f['arena_xy'][1]-(163+82*row)),2)
        for box in ([482,59,558,94],[130,172,206,216],[856,63,908,112]):
            damaged=raw.resize((1000,562),Image.Resampling.LANCZOS);damaged.paste((0,0,0),box)
            self.assertNotEqual(r.recognize(damaged).state,'arena_rivals')

    def test_no_ready_rivals_returns_to_dragon_and_unknown_buttons_never_challenge(self):
        self.a.set_phase('drain')
        o=Observation('arena_rivals',{'wings':5,'rival_ready':False,'arena_action':None,'arena_xy':None}, {})
        self.step(o);self.assertEqual(self.a.phase,'return');self.assertEqual(self.f.adb.taps,[])
        self.assertTrue(self.w.store.flag(self.w.id,'arena_return_dragon'))
        self.a.set_phase('')
        self.step(Observation('dungeon_home',{'arena_layout':'arena_home_basic','wings':5}, {}),22)
        self.assertEqual(self.a.phase,'');self.assertEqual(self.f.adb.taps,[])
        self.a.set_phase('drain')
        o=Observation('arena_rivals',{'wings':5,'rival_ready':None,'arena_action':None,'arena_xy':None}, {})
        self.step(o,20);self.step(o,201)
        self.assertEqual(self.f.adb.taps,[]);self.assertEqual(self.w.reason,'arena_navigation_unverified')

    def test_probe_below_five_returns_home_without_opening_arena(self):
        for wings in range(11):
            self.a.set_phase('probe');self.a.last_input=-100
            o=Observation('dungeon_map',{'arena_layout':'arena_world_events','wings':wings,
                'arena_action':'arena_building','arena_xy':[104,138],'world_return_xy':[949,519]}, {})
            self.step(o)
            self.assertEqual(self.w.last_action,'arena_return_home' if wings<5 else 'arena_building',wings)
            self.assertEqual(self.a.phase,'return' if wings<5 else 'drain',wings)

    def test_return_world_uses_verified_back_and_changed_frame_prevents_click(self):
        self.a.set_phase('return')
        o=Observation('dungeon_map',{'arena_layout':'arena_world_events','world_return_xy':[949,519]}, {})
        self.w.rec.changed=Observation('unknown',{},{});self.w.rec.calls=1
        self.step(o);self.assertEqual(self.f.adb.taps,[])
        self.w.rec.changed=None
        self.step(o,22);self.assertEqual(self.w.last_action,'arena_return_home')

    def test_map_without_saved_phase_reconciles_route_from_fresh_wings(self):
        for wings in (0,4,5,10):
            self.a.set_phase('');self.a.last_input=-100
            o=Observation('dungeon_map',{'arena_layout':'arena_world_events','wings':wings,
                'arena_action':'arena_building','arena_xy':[104,138],'world_return_xy':[949,519]}, {})
            self.step(o)
            self.assertEqual(self.w.last_action,'arena_return_home' if wings<5 else 'arena_building')

    def test_unknown_budget_survives_restart_and_known_map_recovers(self):
        self.a.set_phase('probe')
        with patch('swmanager.arena.time.time',return_value=1000):
            self.step(Observation('unknown',{},{}))
        w,adb,rec=self.f.worker(self.w.id);w.cfg.update(arena_rivals_enabled=True,auto_initial_dragon=True)
        self.assertEqual(w.store.flag(w.id,'arena_unknown_since'),1000)
        with patch('swmanager.arena.time.time',return_value=1181):
            w.arena_cycle.tick(Observation('unknown',{},{}),22)
        self.assertTrue(w.paused.is_set());self.assertEqual(w.reason,'arena_navigation_unverified')
        self.assertEqual(adb.taps,[])
        rec.observation=Observation('dungeon_map',{'arena_layout':'arena_world_events','wings':4,
            'world_return_xy':[949,519]}, {})
        w.next_recovery_check=0
        w.check_recovery(25);w.check_recovery(26)
        self.assertFalse(w.paused.is_set());self.assertEqual(adb.taps,[])

    def test_manual_stop_and_unresolved_operation_keep_priority(self):
        o=Observation('dungeon_map',{'arena_layout':'arena_world_events','wings':4,
            'world_return_xy':[949,519]}, {})
        self.a.set_phase('probe')
        for event in (self.w.paused,self.w.emergency,self.w.stop):
            event.set();self.step(o);event.clear()
        self.w.operation='unverified-sale';self.step(o)
        self.assertEqual(self.f.adb.taps,[])

    def test_dimension_known_navigation_recovers_and_resets_old_unknown_budget(self):
        c=self.w.dimension_cycle;c.start('karzhan')
        c.task['unknown_since']=1;c.save()
        self.w.pause('dimension_screen_unverified');self.w.next_recovery_check=0
        o=Observation('dungeon_home',{'menu':'basic','facility_button':[700,330]}, {})
        self.w.rec.observation=o
        self.w.check_recovery(20);self.w.check_recovery(21)
        self.assertFalse(self.w.paused.is_set())
        self.w.streak=2
        c.tick(o,23)
        self.assertNotIn('unknown_since',c.task)
        self.assertEqual(self.w.last_action,'dimension_select_facility')

    def test_first_windows_capture_retry_is_fast_only_once_then_rate_limited(self):
        from swmanager.engine import WindowsInputError
        self.w.pause('windows_window_obscured');self.w.next_recovery_check=0
        with patch.object(self.f.adb,'capture',side_effect=WindowsInputError('windows_window_obscured')) as capture:
            self.w.check_recovery(100);self.assertEqual(self.w.next_recovery_check,101)
            self.w.check_recovery(101);self.assertEqual(self.w.next_recovery_check,161)
            self.w.check_recovery(120);self.assertEqual(capture.call_count,2)

class InterruptedArenaMenus(unittest.TestCase):
    def fixture(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.cfg['arena_rivals_enabled']=True;w.streak=2
        w.rec.profile['size']=[1000,562]
        for key in ('close_map_list','raid_close','raid_cancel_preparation','return_home_map','close_repeat_world'):
            w.rec.profile['actions'][key]=[900,50]
        from unittest.mock import Mock
        w.arena_cycle.tap=Mock(return_value=True)
        return f,w,w.arena_cycle

    def test_all_active_arena_phases_escape_cairos_list(self):
        for phase in ('probe','drain','return'):
            f,w,a=self.fixture();a.phase=phase
            o=Observation('dungeon_list',{'dungeon':'giant','hard_visible':True},{})
            self.assertTrue(a.tick(o,20))
            self.assertEqual(a.tap.call_args.args[1:3],('close_map_list',[900,50]))
            self.assertEqual(a.phase,phase)

    def test_raid_exit_and_failed_route_are_bounded(self):
        f,w,a=self.fixture();a.phase='drain'
        o=Observation('dungeon_list',{'dungeon':'raid','raid_screen':'difficulty'},{})
        for stamp in (20,23,26,29):a.tick(o,stamp)
        self.assertEqual(a.tap.call_count,3)
        self.assertEqual(a.tap.call_args.args[1],'raid_close')
        self.assertTrue(w.paused.is_set())

    def test_unresolved_operation_blocks_menu_navigation(self):
        f,w,a=self.fixture();a.phase='drain';w.operation='pending-sale'
        a.tick(Observation('dungeon_list',{'dungeon':'giant'},{}),20)
        a.tap.assert_not_called()

if __name__=='__main__':unittest.main()
