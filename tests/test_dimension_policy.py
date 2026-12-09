import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from swmanager.dimension import REGIONS
from swmanager.dimension_drops import Catalog,KINDS,probe
from swmanager.vision import Recognizer,Observation
from swmanager.tower_text import parse,read
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]

class DimensionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.c=self.w.dimension_cycle
    def obs(self,state,**facts):return Observation(state,facts,{})
    def test_strict_red_threshold_and_guards(self):
        w=self.w;w.streak=2
        def request(cid,goal,callback):w.activity.task={'enabled':True,'goal':goal}
        # 2026-11-09 user policy: 100 or more starts Inferas (was: over 500).
        for value in (0,99,100,101,629,1000,None,'629'):
            w.activity.task={}
            with patch.object(w.activity,'request',side_effect=request) as call:
                self.assertEqual(self.c.consider_auto(self.obs('dungeon_home',red_energy=value),100),type(value) is int and value>=100)
                self.assertEqual(call.call_count,int(type(value) is int and value>=100))
                if call.called:self.assertEqual(call.call_args.args[1],'dimension:inferath')
        for guard in ('manual','emergency','operation','transition','active'):
            w.activity.task={};w.store.flag(w.id,'manual_pause',guard=='manual')
            w.emergency.clear();w.operation=None;self.c.task={}
            if guard=='emergency':w.emergency.set()
            if guard=='operation':w.operation='tracked'
            if guard=='transition':w.activity.task={'enabled':True}
            if guard=='active':self.c.task={'enabled':True}
            self.assertFalse(self.c.consider_auto(self.obs('dungeon_home',red_energy=900),100),guard)
    def finished(self,**facts):
        return self.obs('dimension_finished',region='inferath',stage=5,count=30,complete_verified=True,
                        retry_verified=True,again_xy=[534,485],select_xy=[133,485],**facts)
    def automatic(self):
        self.c.start('inferath');self.c.task.update(automatic=True,inflight=True)
    def test_automatic_batch_repeats_while_red_energy_remains(self):
        self.automatic()
        self.assertEqual(self.c.decide(self.finished(red_energy=650)),('dimension_again',[534,485]))
        self.assertFalse(self.c.exiting);self.assertEqual(self.c.task['completed'],{'inferath':30})
        self.c.decide(self.finished(red_energy=650))          # same screen again: counted once
        self.assertEqual(self.c.task['completed'],{'inferath':30})
    def test_automatic_batch_sells_and_returns_when_energy_is_spent(self):
        self.automatic()
        self.assertIsNone(self.c.decide(self.finished(red_energy=4)))   # below one run
        self.assertTrue(self.c.exiting);self.assertEqual(self.c.task['completed'],{'inferath':30})
        self.assertFalse(self.c.task.get('resume_after_arena'))
    def test_arena_has_priority_at_batch_end_then_dimension_resumes(self):
        w=self.w;w.cfg['arena_rivals_enabled']=True;w.streak=2
        w.arena_cycle.wings_snapshot={'count':6,'updated':0}
        self.automatic()
        self.assertIsNone(self.c.decide(self.finished(red_energy=60)))
        self.assertTrue(self.c.exiting);self.assertEqual(self.c.task['exit_reason'],'arena_priority')
        self.assertTrue(self.c.task['resume_after_arena'])
        self.c.task.update(enabled=False,phase='exited')
        def request(cid,goal,callback):w.activity.task={'enabled':True,'goal':goal}
        with patch.object(w.activity,'request',side_effect=request) as call:
            # Home still shows 5+ wings: Arena's turn, no dimension start.
            self.assertFalse(self.c.consider_auto(self.obs('dungeon_home',red_energy=60,wings=6),100))
            w.arena_cycle.wings_snapshot={'count':0,'updated':0}
            # Wings spent: resume below 100 because the batch was only paused for Arena.
            self.assertTrue(self.c.consider_auto(self.obs('dungeon_home',red_energy=60,wings=0),100))
            self.assertEqual(call.call_args.args[1],'dimension:inferath')
    def test_trial_in_front_repeats_the_batch_instead_of_waiting_for_arena(self):
        # 2026-12-09 20:58 훈익: Arena cannot run while the Trial owns the screen, so a batch that
        # ended for 'arena_priority' left 452 red energy idle until the Trial ended.
        w=self.w;w.cfg['arena_rivals_enabled']=True;w.streak=2
        w.arena_cycle.wings_snapshot={'count':6,'updated':0}
        w.tower_cycle.task={'enabled':True,'mode':'normal','phase':'battle','background_dimension':True}
        self.automatic()
        self.assertEqual(self.c.decide(self.finished(red_energy=452)),('dimension_again',[534,485]))
        self.assertFalse(self.c.exiting)
        w.tower_cycle.task['suspended_by']='arena'      # Arena really took the screen: it goes first
        self.c.task['inflight']=True
        self.assertIsNone(self.c.decide(self.finished(red_energy=452)))
        self.assertEqual(self.c.task['exit_reason'],'arena_priority')
    def test_arena_check_from_running_dungeon_hands_home_to_dimension(self):
        # Priority Arena > dimension > dungeon: the 10-minute Arena check found
        # 2 wings while a dungeon ran; with 150 red energy it must not go back.
        w=self.w;w.cfg['arena_rivals_enabled']=True;w.streak=2
        a=w.arena_cycle;a.set_phase('probe')
        home=self.obs('dungeon_home',red_energy=150,wings=2,menu='repeat',arena_layout='arena_home_repeat',
                      arena_action='arena_deselect',arena_xy=[218,420])
        w.rec.observation=home
        taps=len(self.f.adb.taps)
        self.assertTrue(a.tick(home,100))
        self.assertEqual(a.phase,'');self.assertEqual(len(self.f.adb.taps),taps)   # no return tap
        def request(cid,goal,callback):w.activity.task={'enabled':True,'goal':goal}
        with patch.object(w.activity,'request',side_effect=request) as call:
            self.assertTrue(self.c.consider_auto(home,101))
            self.assertEqual(call.call_args.args[1],'dimension:inferath')
    def test_fresh_start_below_hundred_waits_without_resume_flag(self):
        w=self.w;w.streak=2
        with patch.object(w.activity,'request') as call:
            self.assertFalse(self.c.consider_auto(self.obs('dungeon_home',red_energy=60),100))
            call.assert_not_called()
    def test_probe_never_starts_battle_or_advances_before_modal_closes(self):
        self.c.start('all');self.c.task['inspect_only']=True
        listing=self.obs('dimension_list',region='karzhan',guardian_selected=True,drop_xy=[820,116],stage=5,unlocked=True,red_cost=5,start_xy=[830,494],close_xy=[899,51])
        self.assertEqual(self.c.decide(listing)[0],'dimension_drop_overview')
        overview=self.obs('dimension_drops',close_xy=[705,76],items={k:[662,123] for k in KINDS})
        names=['격노','활력','칼날','인내','응보']
        for kind in KINDS:
            self.assertEqual(self.c.decide(overview)[0],'dimension_drop_'+kind)
            detail=self.obs('dimension_drop_sets',sets=names,stage=5,close_xy=[698,83])
            self.assertEqual(self.c.decide(detail)[0],'dimension_close_set_details')
            index=self.c.task['drop_probe']['index']
            self.c.decide(detail);self.assertEqual(self.c.task['drop_probe']['index'],index)
        self.assertEqual(self.c.decide(overview)[0],'dimension_close_drops')
        self.assertEqual(self.c.decide(listing)[0],'dimension_close_list')
        self.assertEqual(self.c.current(),'ellunia');self.assertFalse(self.c.task['completed'])
        text=Catalog(self.w.cfg['data_dir']).description('karzhan')
        for name in names:self.assertIn(name,text)
        self.assertNotIn('(4세트)',text)
    def test_normal_entry_never_collects_even_if_cache_missing_or_old(self):
        import json
        catalog=Catalog(self.w.cfg['data_dir'])
        for region in REGIONS:
            self.c.task={}
            self.c.start(region)
            listing=self.obs('dimension_list',region=region,guardian_selected=True,
                drop_xy=[820,116],stage=5,unlocked=True,red_cost=5,start_xy=[830,494])
            for cache in ({},{region:{k:{'sets':['격노'],'verified':True,'format':2,
                    'updated':1,'stage':5} for k in KINDS}}):
                catalog.path.write_text(json.dumps(cache),encoding='utf-8')
                before=catalog.path.read_bytes()
                with patch.object(Catalog,'record',side_effect=AssertionError('unexpected collection')):
                    self.assertEqual(self.c.decide(listing)[0],'dimension_choose_five')
                self.assertNotIn('drop_probe',self.c.task)
                self.assertEqual(catalog.path.read_bytes(),before)
        self.assertNotIn('자동 확인',catalog.description('karzhan'))

    def test_old_automatic_probe_closes_modals_and_returns_to_battle(self):
        self.c.start('karzhan')
        for state,action,facts in (
            ('dimension_drop_stage_options','dimension_drop_hide_stages',{'close_options_xy':[450,109]}),
            ('dimension_drop_sets','dimension_close_set_details',{'close_xy':[698,83]}),
            ('dimension_drops','dimension_close_drops',{'close_xy':[705,76]})):
            self.c.task['drop_probe']={'region':'karzhan','index':0}
            self.c.task['drops_done_for_entry']='karzhan'
            self.assertEqual(self.c.decide(self.obs(state,**facts))[0],action)
            self.assertNotIn('drop_probe',self.c.task)
            self.assertNotIn('drops_done_for_entry',self.c.task)
        self.assertEqual(self.c.decide(self.obs('dimension_list',region='karzhan',guardian_selected=True,
            stage=5,unlocked=True,red_cost=5,start_xy=[830,494]))[0],'dimension_choose_five')

    def test_exact_set_and_resource_parsers(self):
        self.assertEqual(parse('5단계 격노(4세트) 치명 피해 +40% 활력(2세트)','dimension_sets'),{'sets':['격노','활력'],'stage':5})
        for s in ('4단계 격노(4세트)','5단계 격노 세트','5단계 격노(4세트) 격노(4세트)'):
            self.assertIsNone(parse(s,'dimension_sets'))
        for n in (0,9,99,499,500,501,629,1000,1150,10000):
            self.assertEqual(parse(f'{n:,}/1,200','home_red_energy'),{'red_energy':n})
        for s in ('629','?29/1200','629/1,2?0','629.5/1200'):
            self.assertIsNone(parse(s,'home_red_energy'))
    def test_actual_home_and_drop_images_across_sizes(self):
        for number,kind in ((1,'timer'),(2,'complete')):
            r=Recognizer(ROOT/'profiles'/f'account{number}.json')
            raw=Image.open(ROOT/'qa-native/dimension-policy'/f'account{number}-home-{kind}.png').convert('RGB')
            for size in (raw.size,(1280,720),(1920,1080)):
                o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'dungeon_home')
                if number==1:self.assertTrue(o.facts.get('facility_button'))
                else:self.assertEqual(o.facts['menu'],'repeat')
        r=Recognizer(ROOT/'profiles/account1.json')
        for name,state in (('karzhan-drops','dimension_drops'),('karzhan-rune-sets','dimension_drop_sets')):
            raw=Image.open(ROOT/'qa-native/dimension-policy'/f'{name}.png').convert('RGB')
            for size in (raw.size,(1280,720),(1920,1080)):
                n=raw.resize(size,Image.Resampling.LANCZOS)
                self.assertEqual(r.dimension.facts(n,n.resize((1000,562),Image.Resampling.LANCZOS))['state'],state)
    def test_mobile_lookup_is_read_only_for_all_six_regions(self):
        from types import SimpleNamespace
        from swmanager.channel_tools import handle
        commands=SimpleNamespace(manager=SimpleNamespace(),worker=lambda _:self.w)
        for key,(name,_) in REGIONS.items():
            result=handle(commands,'owner',f'1번 차원 {name} 드롭')
            self.assertIn(name,str(result));self.assertFalse(self.c.active)
            self.assertEqual(self.f.adb.taps,[])

    def test_default_stage_one_is_not_saved_as_stage_five(self):
        self.c.start('all');self.c.task['inspect_only']=True
        self.c.task['drop_probe']={'region':'karzhan','kind':'rune','index':0}
        self.assertEqual(self.c.decide(self.obs('dimension_drop_sets',selector_xy=[449,109]))[0],'dimension_drop_stage_selector')
        self.assertEqual(self.c.decide(self.obs('dimension_drop_stage_options',five_xy=[396,357]))[0],'dimension_drop_choose_five')
        self.assertFalse(Catalog(self.w.cfg['data_dir']).read())
        r=Recognizer(ROOT/'profiles/account1.json')
        for f,state in [('ellunia-live-detail','dimension_drop_sets'),('drop-stage-options','dimension_drop_stage_options')]:
            raw=Image.open(ROOT/'qa-native/dimension-policy'/f'{f}.png').convert('RGB')
            result=r.dimension.facts(raw,raw.resize((1000,562),Image.Resampling.LANCZOS))
            self.assertEqual(result['state'],state)
            self.assertNotEqual(result.get('stage'),5)

    def test_actual_dimension_result_never_labels_red_as_yellow(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        raw=Image.open(ROOT/'qa-native/dimension-policy/account2-dimension-result.png').convert('RGB')
        r.dimension.exiting=True
        o=r.recognize(raw)
        self.assertEqual(o.state,'finished');self.assertTrue(o.facts['dimension_sale_context'])
        self.assertEqual(o.facts['red_energy'],631);self.assertNotIn('energy',o.facts)
        raw=Image.open(ROOT/'qa-native/dimension-policy/account2-dimension-selection.png').convert('RGB')
        o=r.recognize(raw);self.assertEqual(o.state,'sell_select');self.assertEqual(o.facts['targets'],'1')

    def test_set_label_atlas_reads_actual_screens_and_rejects_joined_description(self):
        import time
        from swmanager.tower_text import TowerText
        for name,expected in [('ellunia-five-sets',['절망','인내','응보','의지','명중']),('karzhan-rune-sets',['격노','활력','칼날','인내','응보'])]:
            raw=Image.open(ROOT/'qa-native/dimension-policy'/f'{name}.png').convert('RGB')
            norm=raw.resize((1000,562),Image.Resampling.LANCZOS);reader=TowerText()
            for _ in range(100):
                result=reader.facts(raw,norm,(315,90,686,481),'dimension_set_labels')
                if result:break
                time.sleep(.1)
            self.assertEqual(result,{'sets':expected})
        self.assertIsNone(parse('절망(4세트) 이내(2세트) 면역위던명중(2세트)','dimension_set_labels'))

    def test_native_region_and_stage_anchors(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        for name in ('account1-manager-regions','account2-manager-regions'):
            raw=Image.open(ROOT/'qa-native/dimension-policy'/f'{name}.png').convert('RGB')
            data=r.dimension.facts(raw,raw.resize((1000,562),Image.Resampling.LANCZOS))
            self.assertEqual(data['state'],'dimension_regions')
            self.assertTrue(data['regions'])
        raw=Image.open(ROOT/'qa-native/dimension-policy/inferath-manager-list.png').convert('RGB')
        data=r.dimension.facts(raw,raw.resize((1000,562),Image.Resampling.LANCZOS))
        self.assertEqual((data['region'],data['stage'],data['red_cost']),('inferath',5,5))
        self.assertTrue(data['unlocked'])
        raw=Image.open(ROOT/'qa-native/dimension-policy/inferath-manager-preparation.png').convert('RGB')
        data=r.dimension.facts(raw,raw.resize((1000,562),Image.Resampling.LANCZOS))
        self.assertEqual((data['state'],data['region'],data['stage'],data['repeat']),('dimension_preparation','inferath',5,30))
        raw=Image.open(ROOT/'qa-native/dimension-policy/lumel-manager-sets.png').convert('RGB')
        data=r.dimension.facts(raw,raw.resize((1000,562),Image.Resampling.LANCZOS))
        self.assertEqual((data['state'],data['stage']),('dimension_drop_sets',5))
        raw=Image.open(ROOT/'qa-native/dimension-policy/inferath-manager-detail.png').convert('RGB')
        data=r.dimension.facts(raw,raw.resize((1000,562),Image.Resampling.LANCZOS))
        self.assertEqual((data['state'],data['stage']),('dimension_drop_stage_options',5))

    def test_real_window_red_ratio_uses_unclipped_original_and_normalized(self):
        raw=Image.open(ROOT/'qa-native/dimension-policy/account2-manager-home.png').convert('RGB')
        norm=raw.resize((1000,562),Image.Resampling.LANCZOS);box=(874,45,989,69)
        native=raw.crop([round(v*raw.size[i%2]/(1000,562)[i%2]) for i,v in enumerate(box)])
        normal=norm.crop(box)
        self.assertEqual(read([native.resize((native.width*2,native.height*2)),normal.resize((normal.width*3,normal.height*3))],'home_red_energy'),{'red_energy':630})

    def test_animated_pointer_outside_name_column_does_not_starve_ocr(self):
        from concurrent.futures import Future
        from threading import BoundedSemaphore
        from swmanager.tower_text import TowerText
        base=Image.open(ROOT/'qa-native/dimension-policy/karzhan-rune-sets.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        other=base.copy();other.paste((120,210,255),(644,112,675,139))
        reader=TowerText();future=Future()
        with patch('swmanager.tower_text.SLOTS',BoundedSemaphore(1)), patch('swmanager.tower_text.POOL.submit',return_value=future) as submit:
            reader.facts(base,base,(315,90,686,481),'dimension_sets')
            reader.facts(other,other,(315,90,686,481),'dimension_sets')
            self.assertEqual(submit.call_count,1)
            future.set_result(None)
