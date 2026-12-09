import unittest
from pathlib import Path
from PIL import Image
from swmanager.dungeons import Navigation
from swmanager.vision import Observation
import test_safety

ROOT=Path(__file__).resolve().parents[1]
class PromotionTests(unittest.TestCase):
    def setUp(self):
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.w.rec.profile['actions']['close_promotion']=[4,5]
    def test_real_offer_resize_and_changed_art_require_registered_close(self):
        nav=Navigation(ROOT/'profiles')
        im=Image.open(ROOT/'profiles/templates/dungeon/dungeon_pass.png').convert('RGB')
        for size in (im.size,(1280,720),(1920,1080)):
            self.assertEqual(nav.facts(im.resize(size)).get('state'),'dungeon_promotion')
        for roi in ([174,109,661,143],[181,307,329,332]):
            damaged=im.resize((1000,562));damaged.paste((0,0,0),roi)
            self.assertEqual(nav.facts(damaged).get('state'),'dungeon_promotion')
        damaged=im.resize((1000,562));damaged.paste((0,0,0),(955,47,991,84))
        self.assertNotEqual(nav.facts(damaged).get('state'),'dungeon_promotion')
        self.assertEqual(nav.facts(Image.new('RGB',(1000,562)),promotion_only=True),{})
        event=Image.open(ROOT/'profiles/templates/dungeon/event_offer.png').convert('RGB')
        for size in (event.size,(1280,720),(1920,1080)):
            self.assertEqual(nav.facts(event.resize(size)).get('state'),'dungeon_promotion')
    def test_all_account_dungeon_pairs_close_and_preserve_transition(self):
        for n in (1,2,3):
            for dungeon in ('giant','dragon','death'):
                w,device,rec=self.f.worker(f'account{n}')
                rec.profile['actions']['close_promotion']=[4,5]
                w.expected={'restart'};w.deadline=5;w.last_action='restart'
                w.remote_ticket={'action':'dungeon:'+dungeon,'phase':'selected','expires':9999999999}
                rec.observation=Observation('dungeon_promotion',{'close_verified':True},{})
                w.tick(0);w.tick(.1)
                self.assertEqual(device.taps,[[4,5]])
                self.assertEqual(w.last_action,'restart')
                self.assertEqual(w.expected,{'restart'})
                self.assertEqual(w.remote_ticket['phase'],'selected')
                rec.observation=Observation('loading',{},{});w.tick(2)
                self.assertGreaterEqual(w.deadline,7)
    def test_purchase_unknown_pause_emergency_and_stale_frame_never_click(self):
        w=self.w;rec=w.rec
        rec.observation=Observation('dungeon_promotion',{'close_verified':True},{})
        w.operation=w.store.begin(w.id,'purchase',w.period(),90,2,180)
        w.tick(0);w.tick(.1)
        self.assertTrue(w.paused.is_set());self.assertEqual(self.f.adb.taps,[])
        w.paused.clear();w.operation=None
        w.tick(2);self.assertEqual(self.f.adb.taps,[]) # Unresolved ledger also blocks.
    def test_close_retry_is_bounded_and_duplicate_purchase_is_never_created(self):
        w=self.w;w.rec.observation=Observation('dungeon_promotion',{'close_verified':True},{})
        for stamp in (0,.1,1,1.1,10,10.1,20,20.1,30,30.1):w.tick(stamp)
        self.assertEqual(len(self.f.adb.taps),3)
        self.assertTrue(w.paused.is_set())
        self.assertEqual(w.reason,'promotion_close_failed')
        self.assertEqual(w.store.unresolved(w.id),[])
    def test_explicit_pause_and_emergency_stay_latched(self):
        for reason in ('user_pause','global_emergency_stop','macro_test'):
            self.w.pause(reason);self.w.next_recovery_check=0
            self.w.rec.observation=Observation('dungeon_promotion',{'close_verified':True},{})
            self.w.tick(100);self.w.tick(200)
            self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.f.adb.taps,[])
