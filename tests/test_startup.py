import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from PIL import Image,ImageDraw
from swmanager.startup import StartupVision,handle
from swmanager.vision import Observation,Recognizer
from swmanager.reports import account_summary
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]
QA=ROOT/'qa-native/startup-20261028'

class StartupTests(unittest.TestCase):
    def setUp(self):self.v=StartupVision(ROOT/'profiles')
    def image(self,name):return Image.open(QA/(name+'.png')).convert('RGB')
    def test_actual_frames_and_resizing(self):
        for name,state in [('download','startup_download'),('notice-checked','startup_notice'),('notice-two','startup_notice'),('title','startup_title'),('mail-empty','startup_mail'),('mail-two','startup_mail')]:
            for size in [(1000,562),(1248,702),(1920,1080)]:
                with self.subTest(name=name,size=size):self.assertEqual(self.v.facts(self.image(name).resize(size,Image.Resampling.LANCZOS)).get('state'),state)
    def test_banner_can_change(self):
        im=self.image('notice-two').resize((1000,562));ImageDraw.Draw(im).rectangle((230,115,775,405),fill='red')
        f=self.v.facts(im);self.assertEqual(f['startup_action'],'startup_notice_close')
    def test_missing_notice_control_forbids_closing(self):
        im=self.image('notice-two').resize((1000,562));ImageDraw.Draw(im).rectangle((740,420,775,460),fill='white')
        self.assertNotEqual(self.v.facts(im).get('startup_action'),'startup_notice_close')
    def test_unknown_checkbox_does_not_toggle(self):
        im=self.image('notice-two').resize((1000,562));ImageDraw.Draw(im).rectangle((238,429,258,451),fill='white')
        f=self.v.facts(im);self.assertEqual(f.get('startup_action'),'');self.assertEqual(f['remember_state'],'unknown')
    def test_empty_checkbox_ticks_before_close(self):
        im=self.image('notice-two').resize((1000,562));ImageDraw.Draw(im).rectangle((238,429,258,451),fill=(75,110,150))
        self.assertEqual(self.v.facts(im).get('startup_action'),'startup_notice_today')
    def test_unknown_background(self):self.assertEqual(self.v.facts(Image.new('RGB',(1000,562))),{})
    def test_notice_precedes_title(self):self.assertEqual(self.v.facts(self.image('notice-two'))['state'],'startup_notice')
    def test_full_recognizer(self):
        rec=Recognizer(ROOT/'profiles/account1.json')
        for name in ('download','notice-two','title','mail-empty'):self.assertTrue(rec.recognize(self.image(name)).state.startswith('startup_'))
    def test_mobile_startup_overrides_saved_battle(self):
        s=account_summary({'id':'account1','state':'startup_notice','last_seen':time.time(),'dungeon':'raid',
            'exploration':{'enabled':True},'progress':{'count':30,'total':30}})
        self.assertEqual(s['title'],'게임 실행 중');self.assertIsNone(s['bar'])

class StartupInputTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.w.streak=2
        self.o=Observation('startup_title',{'startup_action':'startup_start','startup_xy':[500,480]}, {})
        self.w.rec.startup=SimpleNamespace(facts=lambda image:{'state':self.o.state,**self.o.facts})
    def test_fresh_title_input_and_cooldown(self):
        self.w.expected={'old':'route'};handle(self.w,self.o,10)
        self.assertEqual(len(self.f.adb.taps),1);self.assertIsNone(self.w.expected)
        self.w.streak=2;handle(self.w,self.o,11);self.assertEqual(len(self.f.adb.taps),1)
    def test_changed_frame_no_input(self):
        self.w.rec.startup.facts=lambda image:{};handle(self.w,self.o,10);self.assertEqual(self.f.adb.taps,[])
    def test_manual_emergency_and_observe_no_input(self):
        self.w.emergency.set();handle(self.w,self.o,10);self.w.emergency.clear()
        self.w.store.flag(self.w.id,'manual_pause',True);handle(self.w,self.o,20)
        self.w.store.flag(self.w.id,'manual_pause',False);self.w.cfg['mode']='observe';handle(self.w,self.o,30)
        self.assertEqual(self.f.adb.taps,[])
    def test_unresolved_operation_not_replaced(self):
        self.w.operation='existing';handle(self.w,self.o,10)
        self.assertEqual(self.f.adb.taps,[]);self.assertEqual(self.w.reason,'startup_during_unresolved_operation')
    def test_retry_limit(self):
        for n in range(4):self.w.streak=2;handle(self.w,self.o,10+n*6)
        self.assertEqual(len(self.f.adb.taps),3);self.assertEqual(self.w.reason,'startup_route_unverified')
    def test_loading_wait_extends_command_not_battle(self):
        self.w.remote_ticket={'expires':100};o=Observation('startup_loading',{}, {})
        handle(self.w,o,10);handle(self.w,o,20);self.assertEqual(self.w.remote_ticket['expires'],110)
        self.assertEqual(self.f.adb.taps,[])
    def test_timeout_and_reset(self):
        handle(self.w,Observation('startup_loading',{},{}),10)
        handle(self.w,Observation('startup_loading',{},{}),911);self.assertEqual(self.w.reason,'startup_timeout')
        self.assertFalse(handle(self.w,Observation('running',{},{}),912));self.assertIsNone(self.w.startup_route)

if __name__=='__main__':unittest.main()
