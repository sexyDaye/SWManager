import unittest,time
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from swmanager.vision import Observation,Recognizer
from swmanager.reports import progress_text,status_text
from swmanager.windows_input import WindowsInputError
import test_safety as fixture

ROOT=Path(__file__).resolve().parents[1]

class ScreenReconcileTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.t=self.w.tower_cycle

    def stale_trial(self):
        self.t.task={'enabled':True,'target':'both','mode':'normal','verified_mode':'normal',
                     'phase':'launching','inflight':True,'batch_start':51,'batch_end':60,
                     'current_floor':51,'cleared':{'normal':50}}

    def observed(self,state,facts):
        o=Observation(state,facts,{});self.w.rec.observation=o;self.w.streak=2
        return o

    def test_actual_arena_victory_overrides_saved_trial_and_collects_once(self):
        self.stale_trial();self.w.cfg['arena_rivals_enabled']=True
        self.f.screen('arena_victory',{'arena_xy':[495,502],'arena_action':'arena_reward'},10)
        self.assertEqual(self.w.last_action,'arena_reward')
        self.assertEqual(len(self.f.adb.taps),1)
        self.assertEqual(progress_text(self.w.status()),'아레나 보상 수령 중')
        self.assertEqual(self.t.task['suspended_by'],'arena')
        self.f.screen('arena_rivals',{'wings':0,'arena_xy':[800,148]},12)
        self.assertEqual(self.w.arena_cycle.phase,'return')
        self.w.tick(12.2) # The collected result now requires two stable return frames first.
        self.assertEqual(self.w.last_action,'arena_close_rivals') # Close instead of challenging again.

    def test_ready61_reconciles_old51_and_starts61_to70(self):
        self.stale_trial()
        self.t.reconcile(self.observed('tower_map',{'mode':'normal','floor':61,'ready_xy':[499,466]}),10)
        self.assertFalse(self.t.task['inflight']);self.assertEqual(self.t.task['current_floor'],61)
        self.assertEqual(self.t.task['cleared']['normal'],60)
        self.t.tick(self.observed('tower_preparation',{'floor':61,'team_count':5,'auto_progress':True}),12)
        self.assertEqual(self.t.task['batch_start'],61);self.assertEqual(self.t.task['batch_end'],70)
        self.assertEqual(self.w.last_action,'tower_start_batch')

    def test_result90_rebases_old_context_and_proceeds_to91(self):
        self.stale_trial()
        result=self.observed('tower_result',{'mode':'normal','cleared_floor':90,'continue_xy':[496,491]})
        self.t.reconcile(result,10);self.t.tick(result,10)
        self.assertEqual(self.t.task['cleared']['normal'],90)
        self.assertEqual(self.t.task['batch_end'],90)
        self.assertEqual(self.w.last_action,'tower_collect_result')
        self.t.tick(self.observed('tower_summary',{'mode':'normal','cleared_floor':90}),12)
        self.assertEqual(self.w.last_action,'tower_next_floor')
        self.t.tick(self.observed('tower_preparation',{'floor':91,'team_count':5,'auto_progress':True}),14)
        self.assertEqual(self.t.task['batch_end'],100)

    def test_no_saved_task_adopts_observed_trial_but_paused_account_does_not(self):
        result=self.observed('tower_result',{'mode':'normal','cleared_floor':90})
        self.w.pause('user_pause');self.t.reconcile(result,10)
        self.assertFalse(self.t.active);self.assertEqual(self.f.adb.taps,[])
        self.w.resume();self.w.streak=2;self.t.reconcile(result,12)
        self.assertTrue(self.t.active);self.assertEqual(self.t.task['current_floor'],90)
        self.assertEqual(self.f.adb.taps,[]) # Reconciliation itself is observation only.

    def test_paused_startup_reads_current_screen_without_click_or_resume(self):
        self.w.pause('user_pause');self.w.next_recovery_check=0
        self.w.rec.observation=Observation('tower_result',{'mode':'normal','cleared_floor':90},{})
        self.w.check_recovery(10)
        self.assertTrue(self.w.paused.is_set());self.assertIsNotNone(self.w.last_image)
        self.assertIn('90층',progress_text(self.w.status()))
        self.assertEqual(self.f.adb.taps,[])

    def test_startup_failed_passive_capture_retries_quickly(self):
        self.w.pause('user_pause');self.w.next_recovery_check=0
        self.w.device.observe_passive=lambda:(_ for _ in ()).throw(WindowsInputError('windows_window_obscured'))
        self.w.check_recovery(10)
        self.assertEqual(self.w.next_recovery_check,11)
        self.assertEqual(self.w.observation_error,'windows_window_obscured')
        self.assertEqual(self.f.adb.taps,[])

    def test_explicit_follow_resumes_only_selected_account_without_new_dragon(self):
        other,_,_=self.f.worker('other');other.pause('user_pause');self.w.pause('user_pause')
        self.w.store.flag(self.w.id,'dungeon_change_pending','dragon')
        self.t.follow_current('follow','normal',lambda *a:None)
        self.assertFalse(self.w.paused.is_set());self.assertTrue(other.paused.is_set())
        self.assertFalse(self.w.store.flag(self.w.id,'dungeon_change_pending'))
        self.assertIsNone(self.w.remote_ticket);self.assertEqual(self.f.adb.taps,[])

    def test_actual_user90_and_ready61_native_and_scaled(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        for name,state,key,floor in [('victory_normal_90','tower_result','cleared_floor',90),('map_normal_61_user','tower_map','floor',61)]:
            im=Image.open(ROOT/'profiles/templates/tower'/(name+'.png')).convert('RGB')
            for size in (im.size,(1000,562),(1280,720),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,state,(name,size));self.assertEqual(o.facts.get(key),floor,(name,size,o.facts))

    def test_startup_battle_without_stage_digits_never_reaches_dungeon_recovery(self):
        self.t.task={}
        self.f.screen('tower_battle',{},10)
        self.f.screen('tower_battle',{},12)
        self.assertTrue(self.t.active);self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.f.adb.taps,[])
        self.f.screen('tower_battle',{'floor':17},14)
        self.assertEqual(self.t.task['current_floor'],17)
        self.assertIsNone(self.t.task['verified_mode'])
        self.f.screen('tower_result',{'mode':'hard','cleared_floor':20,'continue_xy':[496,491]},16)
        self.f.screen('tower_result',{'mode':'hard','cleared_floor':20,'continue_xy':[496,491]},18)
        self.assertEqual(self.t.task['mode'],'hard')
        self.assertEqual(self.t.task['cleared']['hard'],20)
        self.assertEqual(self.w.last_action,'tower_collect_result')

    def test_unreadable_stage_does_not_present_old_floor_as_current(self):
        self.stale_trial();self.t.task.update(current_floor=74,verified_mode='normal')
        for state in ('tower_battle','unknown'):
            s={'tower':self.t.task,'state':state,'observed_activity':{'state':state,'facts':{}}}
            label=progress_text(s)
            self.assertIn('전투 진행 중 · 층수 확인 중' if state=='tower_battle' else '화면 재확인 중',label)
            self.assertNotIn('74층 진행 중',label)
        s['observed_activity']={'state':'tower_battle','facts':{'floor':75}}
        self.assertIn('75층 진행 중',progress_text(s))

    def test_completed_normal_map_without_summary_switches_to_hard(self):
        self.stale_trial();self.t.task.update(batch_start=91,batch_end=100,phase='result')
        self.t.tick(self.observed('tower_map',{'mode':'normal','mode_complete':True}),10)
        self.assertEqual(self.t.task['mode'],'hard')
        self.assertEqual(self.t.task['cleared']['normal'],100)
        self.assertFalse(self.t.task['inflight'])
        self.assertEqual(self.w.last_action,'tower_open_modes')
        self.t.tick(self.observed('tower_modes',{}),12)
        self.assertEqual(self.w.last_action,'tower_choose_hard')
        self.t.tick(self.observed('tower_map',{'mode':'hard','floor':33,'ready_xy':[499,466]}),14)
        self.t.tick(self.observed('tower_preparation',{'floor':33,'team_count':5,'auto_progress':True}),16)
        self.assertEqual(self.t.task['batch_start'],33);self.assertEqual(self.t.task['batch_end'],40)

    def test_normal100_result_loot_map_then_hard1_to10(self):
        self.stale_trial();self.t.task.update(batch_start=91,batch_end=100,verified_mode='normal')
        self.t.reconcile(self.observed('tower_result',{'mode':'normal','cleared_floor':100,'result_verified':True,'continue_xy':[496,491]}),10)
        self.t.tick(self.observed('tower_result',{'mode':'normal','cleared_floor':100,'continue_xy':[496,491]}),10)
        self.t.tick(self.observed('tower_chest',{'mode':'normal','cleared_floor':100,'chest_verified':True}),12)
        self.assertEqual(self.w.last_action,'tower_open_chest')
        self.t.tick(self.observed('tower_loot',{}),14)
        self.t.tick(self.observed('tower_map',{'mode':'normal'}),16)
        self.assertEqual(self.t.task['mode'],'hard');self.assertEqual(self.w.last_action,'tower_open_modes')
        self.t.tick(self.observed('tower_modes',{}),18)
        self.t.tick(self.observed('tower_map',{'mode':'hard','floor':1,'ready_xy':[499,466]}),20)
        self.t.tick(self.observed('tower_preparation',{'floor':1,'team_count':5,'auto_progress':True}),22)
        self.assertEqual(self.t.task['batch_start'],1);self.assertEqual(self.t.task['batch_end'],10)
        self.assertEqual(self.t.task['target'],'both')

    def test_post_normal_preparation_returns_to_verify_hard_instead_of_pausing(self):
        self.stale_trial();self.t.task.update(cleared={'normal':96},current_floor=100,batch_start=91,batch_end=100)
        prep=self.observed('tower_preparation',{'floor':1,'team_count':5,'auto_progress':True})
        self.t.reconcile(prep,10);self.t.tick(prep,10)
        self.assertEqual(self.w.last_action,'tower_cancel_preparation')
        self.assertFalse(self.w.paused.is_set())
        m=self.observed('tower_map',{'mode':'hard','floor':1,'ready_xy':[499,466]})
        self.t.reconcile(m,12);self.t.tick(m,12)
        self.t.tick(self.observed('tower_preparation',{'floor':1,'team_count':5,'auto_progress':True}),14)
        self.assertEqual(self.t.task['mode'],'hard');self.assertEqual(self.t.task['batch_end'],10)

    def test_user_normal100_reward_recognized_and_collectable_without_digits(self):
        r=Recognizer(ROOT/'profiles/account2.json');im=Image.open(ROOT/'profiles/templates/tower/victory_normal_100_user.png').convert('RGB')
        for size in (im.size,(1280,720),(1920,1080)):
            o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'tower_result');self.assertTrue(o.facts.get('result_verified'))
            self.assertIn(o.facts.get('cleared_floor'),(None,100))
        self.stale_trial()
        result=self.observed('tower_result',{'mode':'normal','result_verified':True,'trial_title_verified':True,'continue_xy':[496,491]})
        self.t.tick(result,10);self.t.tick(result,16)
        self.assertEqual(self.w.last_action,'tower_collect_result')

    def test_actual_preparation_facts_are_json_serializable(self):
        import json
        r=Recognizer(ROOT/'profiles/account2.json')
        o=r.recognize(Image.open(ROOT/'profiles/templates/tower/preparation_normal_71.png').convert('RGB'))
        self.assertEqual(o.facts['team_count'],5)
        self.assertIs(type(o.facts['team_count']),int)
        json.dumps(o.facts)

    def test_verified_chest_opens_without_floor_or_mode_ocr(self):
        self.t.task={}
        o=self.observed('tower_chest',{'chest_verified':True,'trial_title_verified':True})
        self.t.reconcile(o,10);self.t.tick(o,10)
        self.assertEqual(self.w.last_action,'tower_open_chest')
        self.assertEqual(self.t.task['cleared'],{})
        self.assertTrue(self.t.task['needs_reconcile'])
        self.t.tick(self.observed('tower_loot',{}),12)
        self.assertEqual(self.w.last_action,'tower_confirm_loot')

    def test_chest_shape_and_trial_anchors_survive_missing_digits(self):
        r=Recognizer(ROOT/'profiles/account1.json');root=ROOT/'profiles/templates/tower'
        im=Image.open(root/'chest_hard_30.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        ImageDraw.Draw(im).rectangle((485,122,519,151),fill=(35,25,15))
        for size in ((1000,562),(1280,720),(1920,1080)):
            facts=r.tower.facts(im.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(facts.get('state'),'tower_chest',(size,facts))
            self.assertTrue(facts.get('chest_verified'))
            self.assertNotIn('cleared_floor',facts)

    def test_pause_resume_clicks_screen_without_requiring_saved_service(self):
        self.stale_trial();self.t.last_progress=0
        o=self.observed('tower_pause',{})
        self.t.tick(o,10)
        self.assertEqual(self.w.last_action,'tower_resume_after_fold')
        self.assertEqual(self.f.adb.taps[-1],[16,14]) # Canonical centre scaled to fixture's 32x32 frame.
        count=len(self.f.adb.taps)
        self.t.tick(o,11);self.assertEqual(len(self.f.adb.taps),count)
        self.w.pause('user_pause');self.t.tick(o,15)
        self.assertEqual(len(self.f.adb.taps),count)

    def test_user_hard40_chest_fallback_and_actual_pause_are_distinct(self):
        r=Recognizer(ROOT/'profiles/account1.json');root=ROOT/'profiles/templates/tower'
        for name,state in [('chest_hard_40_user','tower_chest'),('pause_after_fold','tower_pause'),('battle_floor_91','tower_battle')]:
            im=Image.open(root/(name+'.png')).convert('RGB')
            for size in (im.size,(1280,720),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,state,(name,size,o.facts))
                if state=='tower_chest':self.assertTrue(o.facts.get('chest_verified'))

    def test_actual_background_completion_during_animation(self):
        r=Recognizer(ROOT/'profiles/account1.json')
        root=ROOT/'profiles/templates/tower'
        for name,state in [('repeat_icon_animation','battle_repeat_complete'),('background_finished','finished'),('background_sold','sold'),('background_running','running')]:
            im=Image.open(root/(name+'.png')).convert('RGB')
            for size in (im.size,(1280,720),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,state,(name,size,o.facts))
        self.stale_trial()
        self.t.tick(self.observed('battle_repeat_complete',{'repeat_complete_xy':[43,81]}),10)
        self.assertEqual(self.w.last_action,'tower_open_completed_dungeon')
        self.assertEqual(self.t.task['service'],'opening')

    def test_energy_stop_mid_batch_returns_through_charge_and_restarts_remainder(self):
        self.stale_trial();self.t.task.update(mode='hard',verified_mode='hard',batch_start=21,batch_end=30)
        self.t.tick(self.observed('tower_result',{'mode':'hard','cleared_floor':27,'energy_shortage':True,'continue_xy':[496,491]}),10)
        self.assertEqual(self.w.last_action,'tower_collect_result')
        self.assertEqual(self.t.task['cleared']['hard'],27)
        self.t.tick(self.observed('tower_loot',{}),12)
        self.t.tick(self.observed('tower_summary',{'mode':'hard','cleared_floor':27,'next_available':True}),14)
        self.assertEqual(self.w.last_action,'tower_next_floor')
        prep=self.observed('tower_preparation',{'floor':28,'team_count':5,'auto_progress':True})
        self.t.reconcile(prep,16);self.t.tick(prep,16)
        self.assertEqual(self.t.task['batch_start'],28);self.assertEqual(self.t.task['batch_end'],30)
        self.assertFalse(self.t.tick(self.observed('charge_method',{'trial_energy':True}),18))
        self.assertFalse(self.t.tick(self.observed('shop',{'energy':'3','balance':'498','product':'III','gain':'300','price':'90'}),20))

    def test_unreadable_result_adopts_mode_and_reward_without_claiming_floor(self):
        self.t.task={}
        o=self.observed('tower_result',{'mode':'hard','trial_title_verified':True,'continue_xy':[496,491]})
        self.t.reconcile(o,10);self.t.tick(o,10);self.t.tick(o,16)
        self.assertTrue(self.t.active);self.assertTrue(self.t.task['inflight'])
        self.assertEqual(self.t.task['cleared'],{})
        self.assertEqual(self.w.last_action,'tower_collect_result')

    def test_actual_energy_shortage_sequence_at_multiple_sizes(self):
        r=Recognizer(ROOT/'profiles/account1.json');root=ROOT/'profiles/templates/tower'
        cases=[('victory_hard_27','tower_result','cleared_floor',27),('summary_hard_27','tower_summary','cleared_floor',27),
               ('preparation_hard_28','tower_preparation','floor',28),('battle_hard_floor_28','tower_battle','floor',28),
               ('battle_floor_83','tower_battle','floor',83),('chest_hard_30','tower_chest','cleared_floor',30),
               ('energy_method_trial','charge_method','trial_energy',True),('shop_trial','shop','energy','3'),
               ('purchase_confirm_trial','purchase_confirm','balance','498'),('purchase_done_trial','purchase_done','energy','304'),
               ('background_shortage_result','finished','energy','300'),('background_shortage_select','sell_select','targets','1'),
               ('background_shortage_sold','sold','energy','300')]
        for name,state,key,value in cases:
            im=Image.open(root/(name+'.png')).convert('RGB')
            for size in (im.size,(1280,720),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,state,(name,size,o.facts))
                self.assertEqual(o.facts.get(key),value,(name,size,o.facts))

    def test_actual_small_window_hard58_battle_at_multiple_sizes(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        im=Image.open(ROOT/'profiles/templates/tower/battle_hard_floor_58.png').convert('RGB')
        for size in (im.size,(1000,562),(1280,720),(1920,1080)):
            o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'tower_battle',(size,o.facts))
            self.assertEqual(o.facts.get('floor'),58,(size,o.facts))

    def test_actual_small_window_hard63_stage_at_multiple_sizes(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        im=Image.open(ROOT/'profiles/templates/tower/battle_hard_floor_63.png').convert('RGB')
        for size in (im.size,(1000,562),(1280,720),(1920,1080)):
            o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'tower_battle',(size,o.facts))
            self.assertEqual(o.facts.get('floor'),63,(size,o.facts))

    def test_actual_small_window_summary_has_next_floor_not_reward(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        im=Image.open(ROOT/'profiles/templates/tower/summary_hard_60_small.png').convert('RGB')
        for size in (im.size,(1000,562),(1280,720),(1920,1080)):
            o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'tower_summary',(size,o.facts))
            self.assertTrue(o.facts.get('next_available'))
            self.assertEqual(o.facts.get('cleared_floor'),60)
            self.assertEqual(o.facts.get('mode'),'hard')

    def test_actual_small_window_preparation_keeps_five_monsters(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        im=Image.open(ROOT/'profiles/templates/tower/preparation_hard_61_small.png').convert('RGB')
        for size in (im.size,(1000,562),(1280,720),(1920,1080)):
            o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'tower_preparation',(size,o.facts))
            self.assertEqual(o.facts.get('team_count'),5)
            self.assertTrue(o.facts.get('auto_progress'))

    def test_actual_live_pause_ignores_animated_background(self):
        r=Recognizer(ROOT/'profiles/account1.json')
        im=Image.open(ROOT/'profiles/templates/tower/pause_hard_67_live.png').convert('RGB')
        for size in (im.size,(1280,720),(1920,1080)):
            o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'tower_pause',(size,o.facts))
        self.stale_trial()
        self.t.last_progress=0
        self.t.tick(self.observed('tower_pause',{}),10)
        self.assertEqual(self.w.last_action,'tower_resume_after_fold')

    def test_yesterday_user_choice_and_pause_at_multiple_sizes(self):
        r=Recognizer(ROOT/'profiles/account1.json')
        for name,state in [('choice_user_20261015','tower_choice'),('pause_user_20261015','tower_pause')]:
            im=Image.open(ROOT/'profiles/templates/tower'/f'{name}.png').convert('RGB')
            for size in (im.size,(878,494),(1280,720),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,state,(name,size,o.facts))
            label=progress_text({'tower':{'verified_mode':'hard','current_floor':54},'state':state})
            self.assertIn('선택 화면' if state=='tower_choice' else 'PAUSE',label)
            self.assertNotIn('54층 진행',label)
        im=Image.open(ROOT/'profiles/templates/tower/choice_user_20261015.png').convert('RGB').resize((1000,562))
        for box in ((290,114,400,153),(600,114,720,153)):
            missing=im.copy();ImageDraw.Draw(missing).rectangle(box,fill=(25,25,25))
            self.assertNotEqual(r.recognize(missing).state,'tower_choice')

    def test_actual_defeated_result_never_becomes_victory(self):
        r=Recognizer(ROOT/'profiles/account2.json')
        im=Image.open(ROOT/'profiles/templates/tower/defeated_hard_67_live.png').convert('RGB')
        for size in (im.size,(1000,562),(1280,720),(1920,1080)):
            o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'tower_defeat_result',(size,o.facts))
            self.assertTrue(o.facts.get('defeat_verified'))
            self.assertEqual(o.facts.get('failed_floor'),67)
            self.assertNotIn('cleared_floor',o.facts)
            label=progress_text({'tower':{},'state':o.state,'observed_activity':{'state':o.state,'facts':o.facts}})
            self.assertIn('패배',label);self.assertNotIn('클리어',label)
        # The same defeat banner without result badges waits for real retry
        # controls; shared Trial title text cannot authorize reward handling.
        pending=im.resize((1000,562));ImageDraw.Draw(pending).rectangle((805,125,955,240),fill=(25,20,20))
        self.assertEqual(r.recognize(pending).state,'tower_defeat_wait')
        loot=Image.open(ROOT/'profiles/templates/tower/defeated_loot_hard_67_live.png').convert('RGB')
        for size in (loot.size,(1280,720),(1920,1080)):
            self.assertEqual(r.recognize(loot.resize(size,Image.Resampling.LANCZOS)).state,'tower_loot')
        retry=Image.open(ROOT/'profiles/templates/tower/defeated_retry_hard_67_live.png').convert('RGB')
        for size in (retry.size,(1000,562),(1280,720),(1920,1080)):
            o=r.recognize(retry.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'tower_defeat')
            self.assertTrue(o.facts.get('failure_verified'))
            self.assertEqual(o.facts.get('failed_floor'),67)
            self.assertNotIn('cleared_floor',o.facts)
        retry=retry.resize((1000,562))
        for box in ((240,280,360,330),(620,280,745,330)):
            missing=retry.copy();ImageDraw.Draw(missing).rectangle(box,fill=(25,20,20))
            self.assertNotEqual(r.recognize(missing).state,'tower_defeat')
        prep=Image.open(ROOT/'profiles/templates/tower/preparation_hard_67.png').convert('RGB')
        for size in (prep.size,(1000,562),(1280,720),(1920,1080)):
            frame=prep.resize(size,Image.Resampling.LANCZOS)
            o=r.recognize(frame);deadline=time.monotonic()+15
            while o.facts.get('floor') is None and time.monotonic()<deadline:
                time.sleep(.1);o=r.recognize(frame)
            self.assertEqual(o.state,'tower_preparation')
            self.assertEqual(o.facts.get('floor'),67)
            self.assertEqual(o.facts.get('team_count'),5)

    def test_choice_recovers_saved_trial_at_actual_ready_without_resetting(self):
        self.stale_trial();self.t.task.update(mode='hard',verified_mode='hard',current_floor=54,cleared={'hard':53})
        self.t.tick(self.observed('tower_choice',{}),10)
        self.assertEqual(self.w.last_action,'tower_choose_trial')
        self.t.tick(self.observed('tower_modes',{}),12)
        self.assertEqual(self.w.last_action,'tower_choose_hard')
        ready=self.observed('tower_map',{'mode':'hard','floor':55,'ready_xy':[500,350]})
        self.t.reconcile(ready,14);self.t.tick(ready,14)
        self.assertEqual(self.w.last_action,'tower_select_floor')
        self.assertEqual(self.t.task['current_floor'],55)
        self.t.tick(self.observed('tower_preparation',{'floor':55,'team_count':5,'auto_progress':True}),16)
        self.assertEqual(self.w.last_action,'tower_start_batch')
        self.assertEqual((self.t.task['batch_start'],self.t.task['batch_end']),(55,60))

    def test_yesterday_pause_after_background_fold_keeps_task_and_stop_guards(self):
        self.stale_trial();self.t.task.update(service='folding',current_floor=43)
        self.t.last_progress=0
        self.t.tick(self.observed('tower_pause',{}),10)
        self.assertEqual(self.w.last_action,'tower_resume_after_fold')
        self.t.tick(self.observed('tower_battle',{'floor':43}),14)
        self.assertNotIn('service',self.t.task)
        count=len(self.f.adb.taps)
        self.w.pause('user_pause');self.t.tick(self.observed('tower_pause',{}),20)
        self.assertEqual(len(self.f.adb.taps),count)

    def test_chest_annotations_can_flicker_but_floor_mismatch_still_blocks(self):
        self.stale_trial()
        facts={'trial_title_verified':True,'mode':'hard','cleared_floor':78,'chest_verified':True}
        o=self.observed('tower_chest',{**facts,'energy_shortage':True})
        self.w.rec.changed=Observation('tower_chest',{**facts,'result_verified':True},{})
        self.w.rec.calls=1
        self.assertTrue(self.t.tap(o,'tower_open_chest',[496,340],10))
        count=len(self.f.adb.taps)
        self.w.streak=2
        self.w.rec.changed=Observation('tower_chest',{**facts,'cleared_floor':79},{})
        self.w.rec.calls=1
        self.assertFalse(self.t.tap(o,'tower_open_chest',[496,340],20))
        self.assertEqual(len(self.f.adb.taps),count)

    def test_ready_other_digits_fonts_and_borders_never_drop_a_digit(self):
        r=Recognizer(ROOT/'profiles/account2.json').tower
        fonts=[Path('C:/Windows/Fonts/arialbd.ttf'),Path('C:/Windows/Fonts/tahomabd.ttf')]
        fonts=[p for p in fonts if p.exists()]
        if not fonts:self.skipTest('Windows test fonts unavailable')
        # Synthetic numeric unit cases, not evidence of actual cleared floors.
        for font_path in fonts:
            for floor in (1,6,8,9,11,16,18,19,61,68,69,77,87,89,90,99,100):
                for color in ((255,225,5),(225,175,15)):
                    im=Image.new('RGB',(1000,562),(45,30,18));d=ImageDraw.Draw(im)
                    d.text((490,451),str(floor),font=ImageFont.truetype(str(font_path),18),fill=color,anchor='mm')
                    d.line((529,425,529,480),fill=(220,160,20),width=2)
                    value=r.number(im,im,(450,430,530,471),ready=True)
                    self.assertIn(value,(None,floor),(font_path.name,floor,color,value))

if __name__=='__main__':unittest.main()
