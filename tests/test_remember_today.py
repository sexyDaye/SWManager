import unittest
from pathlib import Path
from PIL import Image,ImageDraw
import test_battle_continue as fixture
from swmanager.vision import Observation
from swmanager.battle_continue import handle,remember_facts,pending
ROOT=Path(__file__).resolve().parents[1]
UNCHECKED=Observation('battle_continue_confirm',{'confirmed':'true','remember_state':'unchecked','remember_xy':[399.5,292.5]}, {})
CHECKED=Observation('battle_continue_confirm',{'confirmed':'true','remember_state':'checked','remember_xy':[399.5,292.5]}, {})
class RememberTodayTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.BattleContinueTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w,self.adb,self.rec=self.f.worker('today')
    def step(self,o,t):
        self.rec.observation=o;self.w.streak=2;return handle(self.w,o,t)
    def test_tick_then_fresh_checked_proof_before_yes_and_no(self):
        for cancel in (False,True):
            w,adb,rec=self.f.worker('cancel-'+str(cancel))
            if cancel:w.activity.task={'enabled':True,'goal':'pause'}
            rec.observation=UNCHECKED;w.streak=2;handle(w,UNCHECKED,100)
            self.assertEqual(w.last_action,'check_battle_continue_today');self.assertEqual(len(adb.taps),1)
            w.streak=2;handle(w,UNCHECKED,102);self.assertEqual(len(adb.taps),1)
            rec.observation=CHECKED;w.streak=2;handle(w,CHECKED,104)
            self.assertEqual(w.last_action,'cancel_battle_continue' if cancel else 'confirm_start')
            self.assertEqual(len(adb.taps),2);self.assertTrue(w.battle_continue_gate['remember_checked'])
    def test_already_checked_never_toggles_back_off(self):
        self.step(CHECKED,100);self.assertEqual(self.w.last_action,'confirm_start');self.assertEqual(len(self.adb.taps),1)
    def test_unknown_or_disappeared_checkbox_never_confirms(self):
        o=Observation('battle_continue_confirm',{'confirmed':'true','remember_state':'unknown'}, {})
        self.step(o,100);self.assertFalse(self.adb.taps);self.assertFalse(pending(self.w))
        self.assertEqual(self.w.plan(o)[0],'wait')
    def test_pending_tick_survives_restart_without_second_toggle(self):
        self.step(UNCHECKED,100)
        w,adb,rec=self.f.worker('today');rec.observation=UNCHECKED;w.streak=2
        handle(w,UNCHECKED,102);self.assertFalse(adb.taps)
        rec.observation=CHECKED;w.streak=2;handle(w,CHECKED,104)
        self.assertEqual(w.last_action,'confirm_start');self.assertEqual(len(adb.taps),1)
    def test_actual_empty_and_synthetic_tick_across_sizes_fail_closed_on_ambiguity(self):
        im=Image.open(ROOT/'qa-native/battle-continue-0.1.67/actual-karzhan-modal.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        checked=im.copy();ImageDraw.Draw(checked).line([(393,291),(398,297),(407,283)],fill=(255,215,90),width=3)
        for image,state in ((im,'unchecked'),(checked,'checked')):
            for size in ((1002,564),(937,527),(1280,720),(1920,1080)):
                self.assertEqual(remember_facts(image.resize(size,Image.Resampling.LANCZOS),ROOT/'profiles')['remember_state'],state)
        for box,color in [((420,280,616,304),(70,44,26)),((388,281,411,304),(255,220,100)),((392,285,408,300),(70,180,255))]:
            bad=im.copy();bad.paste(color,box)
            self.assertNotEqual(remember_facts(bad,ROOT/'profiles')['remember_state'],'checked')
