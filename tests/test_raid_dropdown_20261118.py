import unittest
from pathlib import Path
from unittest.mock import Mock
from PIL import Image
from swmanager.raid import input_ready,record_input
from swmanager.vision import Recognizer,Observation
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]

class Dropdown(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def worker(self,n):
        w,adb,r=self.f.worker('account'+str(n));w.cfg['arena_rivals_enabled']=False;w.cfg['stable_frames']=1
        r.profile['size']=[32,32]
        for name in ('raid_difficulty','raid_choose_five','raid_enter','raid_repeat_30','raid_start'):
            r.profile['actions'][name]=[4,5]
        return w,adb,r
    def test_actual_open_dropdown_is_recognized_in_all_profiles_and_scales(self):
        im=Image.open(ROOT/'qa-native/oxjeol-raid-20261118/account2-before.png')
        for n in range(1,4):
            rec=Recognizer(ROOT/f'profiles/account{n}.json')
            for size in ((1920,1080),(1280,720),(1000,562)):
                o=rec.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual((o.state,o.facts.get('raid_screen')),('dungeon_list','options'))

    def test_worker_does_not_close_open_dropdown_and_starts_only_five_thirty_all_accounts(self):
        for n in range(1,4):
            w,adb,r=self.worker(n);done=Mock()
            w.remote_ticket={'id':'raid-test','action':'dungeon:raid','phase':'requested','callback':done,'expires':1e12}
            def step(now,state,**facts):
                r.observation=Observation(state,facts,{});w.tick(now)
            step(100,'dungeon_list',dungeon='raid',raid_screen='difficulty',difficulty='other')
            self.assertEqual(w.last_action,'raid_difficulty');self.assertEqual(len(adb.taps),1)
            step(100.35,'dungeon_list',dungeon='raid',raid_screen='difficulty',difficulty='other')
            self.assertEqual(len(adb.taps),1)
            step(100.7,'dungeon_list',dungeon='raid',raid_screen='options');self.assertEqual(len(adb.taps),1)
            step(101.4,'dungeon_list',dungeon='raid',raid_screen='options')
            self.assertEqual(w.last_action,'raid_choose_five');self.assertEqual(len(adb.taps),2)
            step(102.8,'dungeon_list',dungeon='raid',raid_screen='difficulty',difficulty='5')
            self.assertEqual(w.last_action,'raid_enter')
            step(104.2,'restart',dungeon='raid',raid_screen='preparation',difficulty='5',repeat='10')
            self.assertEqual(w.last_action,'raid_repeat_30');self.assertEqual(len(adb.taps),4)
            step(104.6,'restart',dungeon='raid',raid_screen='preparation',difficulty='5',repeat='10')
            self.assertEqual(len(adb.taps),4)
            step(105.6,'restart',dungeon='raid',raid_screen='preparation',difficulty='5',repeat='30')
            self.assertEqual(w.last_action,'raid_start');self.assertEqual(len(adb.taps),5)
            step(107,'running',dungeon='raid',difficulty='5',battle_supported=True)
            self.assertIsNone(w.remote_ticket);self.assertEqual(w.store.flag(w.id,'dungeon'),'raid')
            self.assertEqual(done.call_args.args[1],'succeeded');self.assertFalse(w.store.unresolved(w.id))

    def test_same_dropdown_loop_is_bounded_even_when_options_alternate(self):
        for n in range(1,4):
            w,adb,_=self.worker(n)
            a=Observation('dungeon_list',dict(dungeon='raid',raid_screen='difficulty',difficulty='other'),{})
            b=Observation('dungeon_list',dict(dungeon='raid',raid_screen='options'),{})
            for now in (100,104,108):
                self.assertTrue(input_ready(w,'raid_difficulty',a,now));record_input(w,'raid_difficulty',a,now)
                self.assertTrue(input_ready(w,'raid_choose_five',b,now+1.3));record_input(w,'raid_choose_five',b,now+1.3)
            self.assertFalse(input_ready(w,'raid_difficulty',a,112));self.assertTrue(w.paused.is_set())
            self.assertEqual(adb.taps,[])

    def test_checkbox_retoggle_requires_three_seconds(self):
        w,_,_=self.worker(2);o=Observation('restart',dict(dungeon='raid',raid_screen='preparation',difficulty='5',repeat='10'),{})
        record_input(w,'raid_repeat_30',o,100)
        for now in (100.3,101.4,102.9):self.assertFalse(input_ready(w,'raid_repeat_30',o,now))
        self.assertTrue(input_ready(w,'raid_repeat_30',o,103.1))

    def test_user_stops_and_unresolved_operations_never_authorize_raid_input(self):
        for case in ('paused','emergency','stop','manual','operation','unresolved'):
            w,adb,_=self.worker(2);o=Observation('dungeon_list',dict(raid_screen='options'),{})
            if case=='paused':w.paused.set()
            elif case=='emergency':w.emergency.set()
            elif case=='stop':w.stop.set()
            elif case=='manual':w.store.flag(w.id,'manual_pause','user_pause')
            elif case=='operation':w.operation='op'
            else:w.store.unresolved=Mock(return_value=[('op','purchase','uncertain')])
            self.assertFalse(input_ready(w,'raid_choose_five',o,100));self.assertEqual(adb.taps,[])

if __name__=='__main__':unittest.main()
