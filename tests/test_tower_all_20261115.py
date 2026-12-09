import unittest,time
from unittest.mock import Mock
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer,Observation
from swmanager.reports import readable_summary,format_report
import test_safety
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule
ROOT=Path(__file__).resolve().parents[1];QA=ROOT/'qa-native/tower-all-20261115'

class TowerAll(unittest.TestCase):
    def setUp(self):
        self.f=test_safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w

    def test_exact_60_scoped_to_trial_shortage_for_all_accounts(self):
        w=self.w;w.cfg['recharge_min_crystals']=2000
        for a in ('account1','account2','account3'):
            w.id=a;w.tower_cycle.task={'enabled':True,'energy_detour':True}
            facts={'product':'II','gain':200,'price':60,'balance':60,'energy':1}
            w.check_charge(facts)
            self.assertEqual(w.plan(Observation('shop',facts,{}))[0],'select_product')
            self.assertEqual(w.baseline['price'],60)
            for change in ({'balance':59},{'price':90},{'gain':300},{'product':'III'}):
                with self.assertRaises(ValueError):w.check_charge({**facts,**change})
            w.tower_cycle.task['enabled']=False
            with self.assertRaises(ValueError):w.check_charge(facts)

    def test_real_shortage_and_exact_product_and_price(self):
        for a in ('account1','account2','account3'):
            rec=Recognizer(ROOT/f'profiles/{a}.json');rec.tower_charge.enabled=True
            for size in ((1920,1080),(1280,720),(1000,562)):
                def read(name):return rec.recognize(Image.open(QA/name).convert('RGB').resize(size,Image.Resampling.LANCZOS))
                o=read('shortage29-before.png')
                self.assertEqual(o.state,'tower_result');self.assertTrue(o.facts.get('energy_shortage'),(a,size,o))
                o=read('shop30-after.png')
                self.assertEqual((o.state,o.facts.get('product'),o.facts.get('gain'),o.facts.get('price')),('shop','II',200,60),(a,size,o))
                o=read('select60-after.png')
                self.assertEqual((o.state,o.facts.get('price')),('purchase_confirm',60),(a,size,o))

    def test_floor_status_wins_over_background_energy_hold(self):
        now=time.time()
        for a in ('account1','account2','account3'):
            for floor in (56,81,91,98):
                s={'id':a,'state':'tower_battle','paused':False,'last_seen':now,'energy_hold':True,
                   'dungeon_energy_wait':True,'dimension':{'enabled':True},
                   'tower':{'enabled':True,'inflight':True,'verified_mode':'normal','current_floor':floor,'updated':now},
                   'observed_activity':{'state':'tower_battle','facts':{'floor':floor}}}
                c=readable_summary(s,now)
                self.assertEqual(c['headline'],f'{floor}층 클리어 중')
                self.assertNotIn('번개 회복 대기',format_report([s]))

    def test_price_and_gain_digits_must_match_not_just_the_panel_background(self):
        rec=Recognizer(ROOT/'profiles/account1.json');vision=rec.tower_charge;vision.enabled=True
        raw=Image.open(QA/'shop30-after.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        for index in (1,2):
            box=vision.labels[index][0];changed=raw.copy()
            # Use the actual neighboring 300/90 card's labels on the II card.
            moved=(box[0]+214,box[1],box[2]+214,box[3])
            changed.paste(raw.crop(moved),box[:2])
            self.assertEqual(vision.facts(changed,changed,shop=True,balance=1965,energy=1),{})

    def test_observed_manual_auto_off_and_interrupted_preparation(self):
        for a in ('account1','account2','account3'):
            rec=Recognizer(ROOT/f'profiles/{a}.json');rec.tower.failure_enabled=True
            for size in ((1920,1080),(1280,720),(1000,562)):
                o=rec.recognize(Image.open(QA/'autoplay30-before.png').convert('RGB').resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'tower_battle',(a,size,o));self.assertTrue(o.facts.get('auto_off'))
                o=rec.recognize(Image.open(QA/'close60-after.png').convert('RGB').resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'tower_preparation',(a,size,o));self.assertTrue(o.facts.get('interrupted_auto'))

    def test_manual_battle_adoption_does_not_pause_first_frame(self):
        w=self.w;t=w.tower_cycle
        t.task={'enabled':True,'needs_reconcile':True,'inflight':False,'cleared':{},'mode':'normal'}
        t.tick(Observation('tower_battle',{'floor':58},{}),10)
        self.assertFalse(w.paused.is_set());self.assertTrue(t.task['inflight'])

    def test_defeat_count_is_not_a_retry_limit(self):
        w=self.w;t=w.tower_cycle
        t.task={'enabled':True,'mode':'normal','verified_mode':'normal','cleared':{},'failure_clicks':100}
        o=Observation('tower_defeat',{'failure_verified':True,'retry_xy':[340,312]}, {})
        w.rec.observation=o;w.streak=2
        t.tick(o,10)
        self.assertFalse(w.paused.is_set());self.assertEqual(w.last_action,'tower_retry_same_team')

    def test_single_start_only_at_ten_floor_boundaries(self):
        w=self.w;t=w.tower_cycle
        for floor in (10,20,30,60,80,90,100,1,9,11,29,31,81,91,99):
            t.task={'enabled':True,'mode':'normal','verified_mode':'normal','inflight':False,
                    'energy_detour':True,'retry_pending':True,'cleared':{}}
            o=Observation('tower_preparation',{'floor':floor,'team_count':5,'auto_progress':False,
                'single_start_verified':True,'interrupted_auto':True},{})
            w.rec.observation=o;w.streak=2;before=len(self.f.adb.taps)
            t.tick(o,100.+floor*10.)
            with self.subTest(floor=floor):
                self.assertEqual(len(self.f.adb.taps)-before,1 if floor%10==0 else 0)
                if floor%10==0:self.assertEqual(t.task['batch_end'],floor)

    def test_trial_background_result_not_owned_by_inferas(self):
        w=self.w
        w.tower_cycle.task={'enabled':True,'mode':'normal','verified_mode':'normal','inflight':True,
            'batch_start':81,'batch_end':90,'current_floor':88,'cleared':{},'service':'opening'}
        w.dimension_cycle.task={'enabled':True,'phase':'running'}
        w.dimension_cycle.tick=Mock(return_value=True)
        w.rec.observation=Observation('finished',{'energy':197,'dungeon':'dragon','difficulty':'hard','battle_supported':True},{})
        w._tick(10.)
        w._tick(12.)
        w.dimension_cycle.tick.assert_not_called()
        self.assertEqual(w.tower_cycle.task['service'],'settling')
        self.assertEqual(w.last_action,'open_sell')

    def test_started_background_is_folded_without_changing_tower_cursor(self):
        w=self.w;t=w.tower_cycle
        t.task={'enabled':True,'service':'settling','mode':'normal','inflight':True,
                'batch_start':81,'batch_end':90,'current_floor':88}
        o=Observation('running',{'energy':190},{});w.rec.observation=o;w.streak=2
        t.tick(o,10.)
        self.assertEqual(w.last_action,'tower_fold_dungeon')
        self.assertEqual((t.task['batch_start'],t.task['batch_end'],t.task['current_floor']),(81,90,88))
        self.assertEqual(t.task['service'],'folding')

    def test_trial_recharge_price_also_applies_during_background_service(self):
        w=self.w;w.tower_cycle.task={'enabled':True,'energy_detour':True,'service':'settling'}
        w.check_charge({'energy':1,'balance':60,'product':'II','gain':200,'price':60})
        s={'state':'finished','last_seen':time.time(),'energy_hold':True,'tower':w.tower_cycle.task,
           'observed_activity':{'facts':{}},'dimension':{'enabled':True}}
        self.assertNotIn('번개 회복 대기',readable_summary(s)['headline'])

if __name__=='__main__':unittest.main()
