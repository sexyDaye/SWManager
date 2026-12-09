"""Both extra dungeons use the same verified 12th-stage path for every account."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from PIL import Image,ImageDraw
from swmanager.dungeons import Navigation,transition,preparation_verified,menu
from swmanager.kairos_extra import route_point,scroll_ready,record_scroll
from swmanager.remote import parse_command
from swmanager.channel_menu import actions
from swmanager.vision import Recognizer,Observation
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1];W=ROOT/'qa-native/extra-dungeons-20261117'

class ExtraDungeons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.nav=Navigation(ROOT/'profiles')
    def test_all_account_controls_and_invalid_stage(self):
        for n in range(1,4):
            for name,key in [('강철','steel'),('강철의 던전','steel'),('심판','punisher'),('심판의 던전','punisher')]:
                self.assertEqual(parse_command(f'{n}번 {name} 12층 30회 시작'),(f'account{n}','dungeon:'+key))
            for text in ('강철 11층 30회 시작','심판 Normal 30회 시작','심판 12층 10회 시작','정령 12층 30회 시작'):
                with self.assertRaises(ValueError):parse_command(f'{n}번 {text}')
            for button in actions(menu(n)):
                if '12층' in button['label']:self.assertTrue(parse_command(button['messageText'])[1] in {'dungeon:steel','dungeon:punisher'})
    def test_all_profiles_native_preparation_and_running(self):
        for n in range(1,4):
            rec=Recognizer(ROOT/f'profiles/account{n}.json')
            for key in ('steel','punisher'):
                frame=Image.open(W/(key+'-hard-ready30.png'))
                for size in (frame.size,(1280,720),(1000,562)):
                    o=rec.recognize(frame.resize(size,Image.Resampling.LANCZOS))
                    self.assertIn(o.state,{'restart','dungeon_restart'})
                    self.assertEqual((o.facts.get('dungeon'),o.facts.get('floor'),o.facts.get('repeat')),(key,12,'30'))
                    self.assertTrue(preparation_verified(o.facts))
                if (W/(key+'-start.png')).exists():
                    o=rec.recognize(Image.open(W/(key+'-start.png')))
                    self.assertEqual(o.state,'running')
                    self.assertEqual((o.facts.get('dungeon'),o.facts.get('floor'),o.facts.get('battle_supported')),(key,12,True))
    def test_name_selection_uses_current_position_and_hard_button(self):
        for key,file in [('steel','steel-floor-list.png'),('punisher','second-floor-list.png')]:
            f=self.nav.facts(Image.open(W/file));self.assertEqual(f['dungeon'],key)
            self.assertTrue(f['hard_unlocked']);self.assertEqual(route_point('choose_hard',f),f['hard_xy'])
            self.assertEqual(route_point('choose_'+key,f),f['dungeon_choices'][key])
        classic=self.nav.facts(Image.open(ROOT/'profiles/templates/dungeon/list_giant.png'))
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups);w=f.w
        for key in ('steel','punisher'):
            w.remote_ticket={'action':'dungeon:'+key,'phase':'requested'}
            self.assertEqual(transition(w,Observation('dungeon_list',classic,{})),('dungeon_scroll_list_down',{'dungeon_list'}))
            native=self.nav.facts(Image.open(W/'steel-floor-list.png'))
            name=transition(w,Observation('dungeon_list',native,{}))[0]
            self.assertEqual(name,'choose_hard' if key=='steel' else 'choose_punisher')
            self.assertIsNotNone(route_point(name,native))
        w.remote_ticket={'action':'dungeon:dragon','phase':'requested'}
        self.assertEqual(transition(w,Observation('dungeon_list',native,{}))[0],'dungeon_scroll_list_up')
    def test_normal_wrong_level_and_unchecked_repeat_never_start(self):
        for key in ('steel','punisher'):
            frame=Image.open(W/(key+'-hard-ready30.png')).resize((1000,562),Image.Resampling.LANCZOS)
            for box in ([360,6,615,36],[772,243,810,268]):
                bad=frame.copy();ImageDraw.Draw(bad).rectangle(box,fill='black')
                if box[0]==360:self.assertNotEqual(self.nav.facts(bad).get('state'),'dungeon_restart')
            for f in ({'dungeon':key,'difficulty':'normal','floor':12},{'dungeon':key,'difficulty':'hard','floor':11},{'dungeon':key,'difficulty':'hard'}):
                self.assertFalse(preparation_verified(f))
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups);w=f.w;w.remote_ticket=None
        for key in ('steel','punisher'):
            self.assertEqual(w.plan(Observation('dungeon_restart',dict(dungeon=key,difficulty='hard',floor=12,repeat='30',energy=50),{}))[0],'start')
            with self.assertRaises(ValueError):w.plan(Observation('dungeon_restart',dict(dungeon=key,difficulty='hard',repeat='30',energy=50),{}))
    def test_scroll_same_frame_budget_and_stop(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups);w=f.w;w.device.drag=lambda *a,**k:None
        name='dungeon_scroll_list_down';o=Observation('dungeon_list',{'dungeon':'giant'},{});w.paused.clear()
        for now in (10,12,14):
            self.assertTrue(scroll_ready(w,name,o,now));record_scroll(w,name,o,now)
        self.assertFalse(scroll_ready(w,name,o,16));self.assertTrue(w.paused.is_set())
    def test_clipped_names_remain_a_list_and_missing_title_never_adopts(self):
        im=Image.open(W/'steel-floor-list.png').resize((1000,562),Image.Resampling.LANCZOS)
        ImageDraw.Draw(im).rectangle((210,150,405,535),fill='black')
        f=self.nav.facts(im)
        self.assertEqual(f['state'],'dungeon_list');self.assertIsNone(f['dungeon'])
        self.assertFalse(f['dungeon_choices'])
        for key in ('steel','punisher'):
            im=Image.open(W/(key+'-start.png')).resize((1000,562),Image.Resampling.LANCZOS)
            self.assertEqual(self.nav.battle_context(im)['dungeon'],key)
            ImageDraw.Draw(im).rectangle((205,62,314,92),fill='black')
            self.assertFalse(self.nav.battle_context(im))
    def test_siege_victory_over_pass_is_dismissed_before_dungeon(self):
        for n in range(1,4):
            rec=Recognizer(ROOT/f'profiles/account{n}.json')
            im=Image.open(W/'account2-live.png');o=rec.recognize(im)
            # This evidence file is copied before live snapshots are refreshed.
            if (W/'siege-over-pass.png').exists():o=rec.recognize(Image.open(W/'siege-over-pass.png'))
            self.assertEqual(o.state,'dungeon_promotion')
            self.assertEqual(o.facts.get('overlay_page'),'siege_end_victory')
    def test_new_targets_keep_energy_boundary_and_blessing_target_restriction(self):
        from swmanager import blessing_mode
        import time
        for n in range(1,4):
            f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups);w=f.w;w.id='account'+str(n)
            w.remote_ticket=None;w.arena_cycle.energy_hold={'active':True}
            for key in ('steel','punisher'):
                w.store.flag(w.id,'dungeon',key)
                for energy in (49,50,140):
                    o=Observation('dungeon_restart',dict(dungeon=key,floor=12,difficulty='hard',repeat='30',energy=energy),{})
                    self.assertEqual(w.hold_blocks_restart(o),energy<50)
                with self.assertRaises(ValueError):blessing_mode.start(w,key,'invalid-extra',lambda *a:None)

if __name__=='__main__':unittest.main()
