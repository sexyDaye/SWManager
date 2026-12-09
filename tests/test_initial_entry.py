import unittest
from pathlib import Path
from types import SimpleNamespace
from PIL import Image
import test_safety as fixture
from swmanager.dungeons import Navigation,transition
from swmanager.vision import Observation,Recognizer
ROOT=Path(__file__).resolve().parents[1]
class InitialEntryTests(unittest.TestCase):
    def test_idle_reentry_preserves_saved_dungeon_after_return_home(self):
        for target in ('giant','death','dragon','raid'):
            with self.subTest(target=target):
                f=fixture.SafetyTests();f.setUp()
                try:
                    w=f.w;w.cfg['auto_initial_dragon']=True;w.rec.profile=self.w.rec.profile
                    w.store.flag(w.id,'dungeon',target)
                    w.rec.observation=Observation('dungeon_list',{'dungeon':'dragon','hard_visible':True,'hard_locked':True},{})
                    for n in range(3):
                        w.tick(100+n*.1)
                        if w.remote_ticket:break
                    self.assertEqual(w.remote_ticket['action'],'dungeon:'+target)
                finally:f.doCleanups()
    def test_home_optional_metadata_does_not_block_verified_navigation(self):
        w=self.w;w.cfg['paired_frame_confirmation']=True
        w.remote_ticket={'id':'initial-a1','action':'dungeon:dragon','initial':True,'phase':'requested','expires':99999,'callback':lambda *a:None}
        w.rec.observation=Observation('dungeon_home',{'menu':'repeat','arena_layout':'arena_home_repeat','wings':0},{})
        w.rec.changed=Observation('dungeon_home',{'menu':'repeat'},{})
        w.tick(0);self.assertEqual(w.last_action,'open_repeat')
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.w=self.f.w
        w=self.w;w.cfg['auto_initial_dragon']=True;w.rec.profile['size']=[32,32]
        for n in ('stop_battle','confirm_stop_battle','select_dungeon','open_cairos','choose_giant','choose_dragon','choose_death','choose_hard','set_repeat_30','open_battle_map','open_map_cairos','open_repeat','close_magic_shop','open_active_battle','select_battle_facility','return_home_map','close_map_list','cancel_preparation'):w.rec.profile['actions'][n]=[4,5]
        w.rec.navigation=SimpleNamespace(specs={'registered':True})
    def test_actual_home_map_shop_and_resize(self):
        nav=Navigation(ROOT/'profiles')
        for source,state in [('village','dungeon_home'),('village_menu_actual','dungeon_home'),('village_basic','dungeon_home'),('scenario_map','dungeon_map'),('magic_shop','dungeon_return'),('scenario_preparation','dungeon_return'),('single_dragon','dungeon_return')]:
            im=Image.open(ROOT/'profiles/templates/dungeon'/f'{source}.png')
            for size in [im.size,(1920,1080),(1280,720)]:
                f=nav.facts(im.resize(size,Image.Resampling.LANCZOS));self.assertEqual(f.get('state'),state,(source,size,f))
                if state=='dungeon_home':self.assertNotIn('battle_button',f)
                if source=='village_basic':self.assertIsNotNone(f.get('facility_button'))
        im=Image.open(ROOT/'profiles/templates/dungeon/village_basic.png').convert('RGB').resize((1000,562))
        im.paste(Image.open(ROOT/'profiles/templates/dungeon/active_repeat_icon.png'),(420,270))
        self.assertEqual(nav.facts(im)['battle_button'],[442,286])
        for name in ['village_battle','village_monster','village_community']:
            altered=im.copy();altered.paste((0,0,0),nav.specs[name]['roi']);self.assertNotEqual(nav.facts(altered).get('state'),'dungeon_home')
    def test_initial_path_and_already_running_preserved(self):
        w=self.w;w.cfg['paired_frame_confirmation']=True;w.rec.observation=Observation('dungeon_home',{'menu':'basic','facility_button':[557,447]},{})
        w.tick(0);w.tick(.1);self.assertTrue(w.remote_ticket['initial']);self.assertFalse(w.store.flag(w.id,'dungeon_change_pending'));w.tick(.2);w.tick(.3)
        self.assertEqual(w.last_action,'select_battle_facility')
        # 2026-11-21 19:45: a requested entry continues from the world map to Cairos (facility may be off screen).
        self.assertEqual(transition(w,Observation('dungeon_map',{},{})),('open_map_cairos',{'dungeon_list'}))
        self.assertEqual(transition(w,Observation('dungeon_return',{'action':'close_magic_shop'},{})),('close_magic_shop',{'dungeon_home','running','dungeon_world','dungeon_map'}))
        self.assertIsNone(transition(w,Observation('running',{},{})));self.assertIsNone(w.remote_ticket)
        self.assertFalse(w.store.flag(w.id,'dungeon_change_pending'))
    def test_verified_back_route_repairs_wrong_preparation_expectation(self):
        w=self.w;w.rec.profile['actions']['cancel_preparation']=[4,5]
        w.remote_ticket={'id':'x','action':'dungeon:dragon','phase':'selected','initial':True,'expires':99999,'callback':lambda *a:None}
        w.expected={'dungeon_restart','restart'};w.deadline=100
        w.rec.observation=Observation('dungeon_return',{'action':'cancel_preparation'},{})
        w.tick(0);w.tick(.1);self.assertEqual(w.last_action,'cancel_preparation');self.assertEqual(w.remote_ticket['phase'],'returning')

    def test_complete_idle_entry_with_real_recognizer_and_scaled_clicks(self):
        for number in (1,2):
            for size in ((1280,720),(1920,1080)):
                f=fixture.SafetyTests();f.setUp()
                try:
                    w=f.w;w.account['id']=w.id='account'+str(number)
                    w.cfg['auto_initial_dragon']=True;w.cfg['paired_frame_confirmation']=True
                    w.rec=Recognizer(ROOT/'profiles'/f'account{number}.json')
                    frames=[('village_basic','select_battle_facility'),('village_menu_actual','open_repeat'),
                            ('world','open_cairos'),('list_giant','choose_dragon'),
                            ('list_dragon','choose_hard'),('account1_dragon_restart','start')]
                    for i,(source,action) in enumerate(frames):
                        image=Image.open(ROOT/'profiles/templates/dungeon'/f'{source}.png').convert('RGB').resize(size,Image.Resampling.LANCZOS)
                        f.adb.capture=lambda image=image:image
                        before=len(f.adb.taps)
                        # Async resource OCR can add optional facts and restart
                        # the stable-frame count before navigation is authorized.
                        for j in range(10):
                            w.tick(i+j*.1)
                            if len(f.adb.taps)>before:break
                        self.assertEqual(len(f.adb.taps),before+1,(number,size,source,w.state,w.frame))
                        self.assertEqual(w.last_action,action)
                    self.assertTrue(w.remote_ticket['initial']);self.assertEqual(w.remote_ticket['phase'],'started')
                    self.assertFalse(w.store.flag(w.id,'dungeon_change_pending'))
                    self.assertEqual(w.store.unresolved(w.id),[])
                finally:f.doCleanups()

    def test_transient_initial_failure_does_not_latch_remote_change(self):
        w=self.w;w.rec.observation=Observation('dungeon_home',{'menu':'basic','facility_button':[557,447]},{})
        w.tick(0);w.tick(.1);w.pause('unknown_screen_persisted')
        self.assertFalse(w.store.flag(w.id,'dungeon_change_pending'))
        w.next_recovery_check=0;w.check_recovery(400);w.check_recovery(461)
        self.assertFalse(w.paused.is_set())
        w.tick(462);w.tick(462.1);self.assertTrue(w.remote_ticket['initial'])

    def test_stops_uncertain_operations_and_other_request_take_priority(self):
        for guard in ('paused','emergency','unresolved','pending','ticket','observe'):
            f=fixture.SafetyTests();f.setUp()
            try:
                w=f.w;w.rec.profile=self.w.rec.profile;w.cfg['auto_initial_dragon']=True;w.rec.observation=Observation('dungeon_home',{'menu':'basic','facility_button':[557,447]},{})
                if guard=='paused':w.pause('user_pause')
                elif guard=='emergency':w.emergency.set()
                elif guard=='unresolved':w.store.begin(w.id,'purchase',w.period(),90,2,180)
                elif guard=='pending':w.store.flag(w.id,'dungeon_change_pending','death')
                elif guard=='ticket':w.remote_ticket={'action':'dungeon:death','phase':'requested','expires':99999,'id':'x','callback':lambda *a:None}
                elif guard=='observe':w.cfg['mode']='observe'
                w.tick(0);w.tick(.1)
                self.assertFalse((w.remote_ticket or {}).get('initial'),guard)
                if guard!='ticket':self.assertEqual(f.adb.taps,[],guard)
            finally:f.doCleanups()
if __name__=='__main__':unittest.main()
