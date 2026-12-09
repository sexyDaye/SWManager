import unittest,time
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer,Observation
from swmanager.dimension import REGIONS
from swmanager.battle_continue import handle,pending
import test_safety as fixture
ROOT=Path(__file__).resolve().parents[1]
POP=Observation('battle_continue_confirm',{'confirmed':'true','remember_state':'checked'}, {})
class BattleContinueTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def worker(self,key):
        w,adb,rec=self.f.worker(key)
        rec.profile.update(size=[32,32],signals={
            'battle_continue_yes':{'roi':[344,343,481,404],'sample_size':[1000,562]},
            'battle_continue_no':{'roi':[520,343,657,404],'sample_size':[1000,562]}})
        rec.observation=POP;w.streak=2
        return w,adb,rec
    def test_yes_across_three_normal_and_six_dimension_targets_with_no_replay(self):
        for key in ['giant','dragon','death','raid']+list(REGIONS):
            w,adb,rec=self.worker(key)
            if key in REGIONS:w.dimension_cycle.start(key);w.dimension_cycle.task.update(inflight=True,phase='starting')
            self.assertTrue(handle(w,POP,100));self.assertEqual(w.last_action,'confirm_start');self.assertEqual(len(adb.taps),1,key)
            w.streak=2;self.assertTrue(handle(w,POP,106));self.assertEqual(len(adb.taps),1)
            self.assertTrue(pending(w))
            handle(w,Observation('dimension_running' if key in REGIONS else 'running',{},{}),107)
            self.assertFalse(pending(w))
    def test_pause_transition_and_inspection_cancel_instead_of_start(self):
        for kind in ('pause','change','inspect','exit','unstarted'):
            w,adb,rec=self.worker(kind)
            if kind in {'pause','change'}:w.activity.task={'enabled':True,'goal':'pause' if kind=='pause' else 'dungeon:dragon'}
            else:
                w.dimension_cycle.start('karzhan')
                w.dimension_cycle.task.update(inspect_only=kind=='inspect',phase='exit_route' if kind=='exit' else 'navigate')
            handle(w,POP,100);self.assertEqual(w.last_action,'cancel_battle_continue',kind)
            self.assertEqual([tuple(p) for p in adb.taps],[(19,21)])
            if kind=='inspect':self.assertEqual(w.dimension_cycle.decide(Observation('dimension_preparation',{'cancel_xy':[870,515]},{}))[0],'dimension_cancel_preparation')

    def test_cancelled_tower_stop_flag_does_not_cancel_other_dungeon_start(self):
        for target in ('giant','dragon','death','raid'):
            w,adb,rec=self.worker('stale-tower-'+target)
            w.tower_cycle.task={'enabled':False,'phase':'cancelled','stop_requested':True,'inflight':True}
            handle(w,POP,100)
            self.assertEqual(w.last_action,'confirm_start',target);self.assertEqual(len(adb.taps),1)
            w.streak=2;handle(w,POP,104);self.assertEqual(len(adb.taps),1)

    def test_tower_stop_is_isolated_from_all_repeat_dungeon_starts(self):
        for target in ['giant','dragon','death','raid']+list(REGIONS):
            w,adb,rec=self.worker('active-tower-stop-'+target)
            w.tower_cycle.task={'enabled':True,'stop_requested':True}
            tower_before=dict(w.tower_cycle.task)
            if target in REGIONS:
                w.dimension_cycle.start(target)
                w.dimension_cycle.task.update(inflight=True,phase='starting')
            handle(w,POP,100)
            self.assertEqual(w.last_action,'confirm_start',target)
            self.assertEqual(len(adb.taps),1,target)
            self.assertEqual(w.tower_cycle.task,tower_before)
            w.streak=2;handle(w,POP,104)
            self.assertEqual(len(adb.taps),1,target)
    def test_manual_emergency_observation_and_unresolved_never_click(self):
        for kind in ('paused','manual','emergency','stop','observe','purchase','sale','unverified'):
            w,adb,rec=self.worker('guard-'+kind)
            if kind=='paused':w.paused.set()
            if kind=='manual':w.store.flag(w.id,'manual_pause',True)
            if kind=='emergency':w.emergency.set()
            if kind=='stop':w.stop.set()
            if kind=='observe':w.cfg['mode']='observe'
            if kind in {'purchase','sale'}:w.store.begin(w.id,kind,'s',90,1,90)
            o=Observation(POP.state,{}, {}) if kind=='unverified' else POP
            handle(w,o,100);self.assertFalse(adb.taps,kind)
            w.emergency.clear();w.cfg['mode']='live'
    def test_changed_frame_rolls_back_unsent_gate_and_restart_preserves_sent_gate(self):
        w,adb,rec=self.worker('persist')
        rec.observation=Observation('running',{},{});handle(w,POP,100)
        self.assertFalse(adb.taps);self.assertFalse(pending(w))
        rec.observation=POP;w.streak=2;handle(w,POP,102);self.assertEqual(len(adb.taps),1)
        other,other_adb,_=self.worker('persist');handle(other,POP,108);self.assertFalse(other_adb.taps)
    def test_dimension_timeout_can_recover_popup_but_sent_unknown_outcome_cannot(self):
        w,adb,rec=self.worker('recover');w.dimension_cycle.start('karzhan')
        w.pause('dimension_screen_unverified');w.next_recovery_check=0
        w.check_recovery(0);w.check_recovery(1)
        self.assertFalse(w.paused.is_set());self.assertFalse(adb.taps)
        w.streak=2;handle(w,POP,100);self.assertEqual(len(adb.taps),1)
        w.pause('dimension_screen_unverified');w.next_recovery_check=0
        w.check_recovery(101);w.check_recovery(102);self.assertTrue(w.paused.is_set())
    def test_actual_modal_over_nine_backgrounds_and_multiple_sizes(self):
        original=Image.open(ROOT/'qa-native/battle-continue-0.1.67/actual-karzhan-modal.png').convert('RGB')
        sources=[ROOT/'profiles/templates/dungeon'/name for name in ('account1_death_restart.png','account1_dragon_restart.png','actual_restart_dragon.png')]
        sources += [ROOT/'qa-native/dimension'/name for name in ('karzhan-prep.jpg','ellunia-list.jpg','lumel-list.jpg','khalderun-list.jpg','saccharion-prep.jpg','inferath-prep.jpg')]
        patch=original.resize((1000,562),Image.Resampling.LANCZOS).crop((207,106,793,452))
        for account in (1,2):
            r=Recognizer(ROOT/f'profiles/account{account}.json');r.dimension.enabled=True
            for source in sources:
                composed=Image.open(source).convert('RGB').resize((1000,562),Image.Resampling.LANCZOS);composed.paste(patch,(207,106))
                for size in ((937,527),(1280,720),(1920,1080)):
                    self.assertEqual(r.recognize(composed.resize(size,Image.Resampling.LANCZOS)).state,POP.state,(source.name,account,size))
            native=original.resize((1002,564),Image.Resampling.LANCZOS)
            for signal in ('battle_continue_text','battle_continue_yes','battle_continue_no'):
                bad=native.copy();bad.paste((20,20,20),tuple(r.profile['signals'][signal]['roi']))
                self.assertNotEqual(r.recognize(bad).state,POP.state,signal)
