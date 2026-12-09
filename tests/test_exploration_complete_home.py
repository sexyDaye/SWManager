import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw
from swmanager.vision import Recognizer,Observation
from tests import test_safety

ROOT=Path(__file__).resolve().parents[1]

class ExplorationCompleteHome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=Recognizer(ROOT/'profiles/account1.json')
        cls.raw=Image.open(ROOT/'qa-native/exploration-complete-20261019/home.png').convert('RGB')

    def setup_worker(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.rec=self.r;w.streak=2;f.adb.capture=lambda:self.raw
        return f,w

    def test_exploration_complete_at_different_sizes_and_positions(self):
        for width in (1000,1182,1280,1920):
            n=self.raw.resize((width,round(width*.562))).resize((1000,562),Image.Resampling.LANCZOS)
            for dx,dy in ((0,0),(70,30),(-55,-35)):
                im=n.copy();im.paste(n.crop((475,261,579,404)),(475+dx,261+dy))
                point=self.r.arena.locate_complete(im,near=[530+dx,299+dy])
                self.assertIsNotNone(point,(width,dx,dy))
                self.assertTrue(self.r.arena.is_exploration_marker(im,point))
        o=self.r.recognize(self.raw)
        self.assertTrue(o.facts.get('exploration_complete'));self.assertFalse(o.facts.get('dungeon_complete'))

    def test_targeted_home_click_does_not_run_full_recognition_twice(self):
        f,w=self.setup_worker();c=w.exploration_cycle;c.begin()
        o=Observation('dungeon_home',{'menu':'basic','exploration_complete':True,'facility_button':[530,299]}, {})
        with patch.object(self.r,'recognize',side_effect=AssertionError('full scan expires input frame')):
            self.assertTrue(c.execute(o,'select_exploration_facility',[530,299],20))
        self.assertEqual(len(f.adb.taps),1)

    def test_paired_home_navigation_uses_fresh_target_without_extra_worker_tick(self):
        f,w=self.setup_worker();c=w.exploration_cycle;c.begin();w.streak=1
        o=Observation('dungeon_home',{'menu':'basic','exploration_complete':True,'facility_button':[530,299]}, {})
        w.cfg['paired_frame_confirmation']=False
        c.execute(o,'select_exploration_facility',[530,299],20)
        self.assertFalse(f.adb.taps)
        w.cfg['paired_frame_confirmation']=True
        with patch.object(self.r,'recognize',side_effect=AssertionError('targeted fresh check only')):
            c.execute(o,'select_exploration_facility',[530,299],20)
        self.assertEqual(len(f.adb.taps),1)

    def test_both_markers_are_reported_and_fresh_check_selects_exploration(self):
        f,w=self.setup_worker()
        im=self.raw.resize((1000,562),Image.Resampling.LANCZOS)
        repeat=Image.open(ROOT/'qa-native/home-recovery/account1-before.png').convert('RGB')
        repeat=repeat.resize(im.size,Image.Resampling.LANCZOS)
        box=(645,326,737,458)
        im.paste(repeat.crop(box),box)
        o=self.r.recognize(im)
        exploration=o.facts.get('exploration_complete_xy')
        dungeon=o.facts.get('dungeon_complete_xy')
        self.assertTrue(o.facts.get('exploration_complete'),o.facts)
        self.assertTrue(o.facts.get('dungeon_complete'),o.facts)
        self.assertLessEqual(max(abs(a-b) for a,b in zip(exploration,[530,299])),3)
        self.assertLessEqual(max(abs(a-b) for a,b in zip(dungeon,[691,372])),3)
        self.assertEqual(o.facts['facility_button'],dungeon)
        f.adb.capture=lambda:im
        self.assertFalse(w.arena_cycle.tap(o,'select_exploration_facility',dungeon,20))
        self.assertTrue(w.arena_cycle.tap(o,'select_exploration_facility',exploration,20))
        self.assertEqual(f.adb.taps,[exploration])
        ImageDraw.Draw(im).rectangle((493,292,568,308),fill='black')
        self.assertFalse(w.arena_cycle.tap(o,'select_exploration_facility',exploration,25))
        self.assertEqual(f.adb.taps,[exploration])

    def test_missing_word_badge_wrong_target_popup_and_stop_reject_input(self):
        for kind in ('word','badge','target','popup','stop'):
            f,w=self.setup_worker()
            o=Observation('dungeon_home',{'menu':'basic','exploration_complete':True,'facility_button':[530,299]}, {})
            im=self.raw.resize((1000,562),Image.Resampling.LANCZOS)
            if kind in {'word','badge'}:ImageDraw.Draw(im).rectangle((493,292,568,308) if kind=='word' else (511,260,554,292),fill='black')
            elif kind=='popup':im=Image.open(ROOT/'qa-native/yellow-return-20261019/rune-inspection.png')
            elif kind=='stop':w.emergency.set()
            f.adb.capture=lambda:im
            self.assertFalse(w.arena_cycle.tap(o,'select_exploration_facility',[600,300] if kind=='target' else [530,299],20),kind)
            self.assertFalse(f.adb.taps,kind)

    def test_financial_action_still_requires_full_fresh_recognition(self):
        f,w=self.setup_worker();w.exploration_cycle.begin()
        o=Observation('exploration_purchase',{'price':150,'gain':500,'balance':400,'energy':22}, {})
        with patch.object(self.r,'recognize',return_value=Observation('unknown',{},{})) as full:
            w.exploration_cycle.execute(o,'confirm_exploration_purchase',[414,344],20,financial='purchase')
            full.assert_called_once()
        self.assertFalse(f.adb.taps);self.assertFalse(f.store.unresolved(w.id))

    def test_sold_clean_mark_scales_and_unsold_loot_is_rejected(self):
        v=self.r.exploration
        raw=Image.open(ROOT/'qa-native/exploration-complete-20261019/loot-sold.png').convert('RGB')
        for width in (800,1000,1182,1280,1920):
            im=raw.resize((width,round(width*.562))).resize((1000,562),Image.Resampling.LANCZOS)
            self.assertTrue(v.mark(im,'sold_mark'),width)
        im=Image.open(v.root/'loot.png').convert('RGB')
        self.assertFalse(v.mark(im,'sold_mark'))

    def test_sale_recovery_audits_selection_without_confirming_or_reselling(self):
        f,w=self.setup_worker();c=w.exploration_cycle;c.begin()
        oid=f.store.begin(w.id,'sale','exploration:'+c.task['id'])
        c.task.update(operation=oid,operation_kind='sale');c.save();w.operation=oid
        w.reason='exploration_sale_unverified';w.paused.set()
        o=Observation('exploration_loot',{'xy':[790,491],'sold_verified':True},{})
        with patch.object(self.r,'recognize',return_value=o):self.assertTrue(c.recover(o))
        self.assertFalse(w.paused.is_set());self.assertTrue(f.store.unresolved(w.id));self.assertFalse(f.adb.taps)
        w.reason='exploration_sale_unverified';w.paused.set();f.store.flag(w.id,'manual_pause',True)
        self.assertFalse(c.recover(o));self.assertTrue(w.paused.is_set())

    def test_common_charge_dialog_continues_exploration_and_low_funds_close_shop(self):
        f,w=self.setup_worker();w.rec=f.rec;f.rec.profile['size']=[1000,562]
        c=w.exploration_cycle;c.begin();c.task['start_sent']=True
        for now,state,facts,action in ((20,'charge_method',{},'open_exploration_shop'),
                (24,'shop',{'product':'III','price':90,'gain':300,'energy':63,'balance':34},'close_exploration_shop')):
            o=Observation(state,facts,{});f.rec.observation=o;w.streak=2
            c.tick(o,now);self.assertEqual(w.last_action,action)
        self.assertTrue(c.task['funds_wait']);self.assertEqual(c.task['phase'],'exit')
        self.assertFalse(f.store.unresolved(w.id));self.assertFalse(c.task.get('start_sent'))

    def test_actual_shop_requires_500_and_150_digits(self):
        v=self.r.exploration;raw=Image.open(ROOT/'qa-native/exploration-complete-20261019/shop.png').convert('RGB')
        for width in (1000,1182,1280,1920):
            im=raw.resize((width,round(width*.562))).resize((1000,562),Image.Resampling.LANCZOS)
            self.assertTrue(v.exact_label(im,'shop',[808,378,875,410]),width)
            self.assertTrue(v.exact_label(im,'shop',[815,317,859,333]),width)
        for box in ((808,378,875,410),(815,317,859,333)):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS);ImageDraw.Draw(im).rectangle(box,fill=(80,50,30))
            self.assertFalse(v.exact_label(im,'shop',box))

    def test_empty_exploration_lobby_exits_without_restarting_or_purchasing(self):
        f,w=self.setup_worker();v=self.r.exploration;v.enabled=True
        raw=Image.open(ROOT/'qa-native/exploration-complete-20261019/lobby.png').convert('RGB')
        o=self.r.recognize(raw);self.assertEqual(o.state,'exploration_lobby')
        c=w.exploration_cycle;c.begin();c.task.update(phase='exit',funds_wait=True)
        w.rec=f.rec;f.rec.observation=o;w.streak=2;c.tick(o,20)
        self.assertEqual(w.last_action,'close_exploration_lobby');self.assertFalse(f.store.unresolved(w.id))
        f.rec.observation=Observation('dungeon_home',{'energy':64,'wings':1},{});c.tick(f.rec.observation,24)
        self.assertFalse(c.active);self.assertEqual(w.reason,'exploration_funds_wait')
