import time,unittest
from pathlib import Path
from PIL import Image,ImageDraw
from swmanager.vision import Observation,Recognizer
from swmanager.remote import parse_command
from swmanager.tower_text import parse
import test_safety as fixture

class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.t=self.w.tower_cycle
        self.w.rec.profile['size']=[1000,562]
        self.w.rec.profile['actions'].update({k:[30,40] for k in ('stop_battle','confirm_stop_battle','close_repeat_world','cancel_preparation')})

    def step(self,state,facts=None,now=2):
        o=Observation(state,facts or {},{});self.w.rec.observation=o;self.w.streak=2
        return o

    def prepare(self,floor=51):
        self.t.start('trial','both',lambda *a:None)
        self.t.task.update(phase='battle',inflight=True,verified_mode='normal',batch_start=floor,batch_end=((floor-1)//10+1)*10,current_floor=floor)

    def test_partial_batch_77_to_80_and_87_to_90(self):
        for floor,end in ((33,40),(77,80),(87,90)):
            self.t.task={'enabled':True,'mode':'normal','phase':'enter','verified_mode':'normal','cleared':{},'inflight':False}
            self.t.tick(self.step('tower_preparation',{'floor':floor,'team_count':5,'auto_progress':True}),floor)
            self.assertEqual(self.t.task['batch_start'],floor);self.assertEqual(self.t.task['batch_end'],end)

    def test_bootstrap_waits_for_observed_new_dragon(self):
        self.t.start('trial','normal',lambda *a:None)
        self.assertFalse(self.t.tick(self.step('dungeon_home'),2))
        # 2026-12-09: the account's own dungeon (none saved here -> Death), never a fixed Dragon.
        self.assertEqual(self.w.remote_ticket['action'],'dungeon:death')
        self.assertEqual(self.w.remote_ticket['phase'],'requested')
        self.assertEqual(self.t.task['phase'],'bootstrap')
        self.w.finish_remote('succeeded','actual running screen')
        self.assertEqual(self.t.task['phase'],'enter')

    def test_background_sale_and_recharge_yield_to_audited_engine(self):
        self.prepare()
        self.t.tick(self.step('tower_battle',{'floor':57,'repeat_complete_xy':[43,135]}),2)
        self.assertEqual(self.t.task['service'],'opening')
        for state in ('finished','sell_select','sell_confirm','sold','restart','charge_method','shop','purchase_confirm','purchase_done'):
            self.assertFalse(self.t.tick(self.step(state),4),state)
        self.t.tick(self.step('running'),6)
        self.assertEqual(self.t.task['service'],'folding')
        self.t.tick(self.step('tower_battle',{'floor':58}),8)
        self.assertNotIn('service',self.t.task)
        self.assertEqual(self.t.task['current_floor'],58)
        self.assertEqual(self.t.task['batch_end'],60)

    def test_world_arena_service_sells_then_restarts_verified_dungeon_and_folds(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        w = self.w
        w.rec.profile['size'] = [32,32]
        w.rec.profile['actions']['close_repeat_world'] = [28,3]
        service = {'at':time.time(),'phase':'settling'}
        w.world_cycle = SimpleNamespace(active=True, task={'dungeon_service':service}, save=Mock(),
            finish_dungeon_service=Mock())
        finish = {'dungeon':'death','difficulty':'hard','battle_supported':True,'energy':'100'}
        self.f.screen('finished',finish,0)
        self.assertEqual(w.last_action,'open_sell')
        self.f.screen('sell_select',{'targets':'0'},2)
        self.f.screen('finished',finish,4)
        self.assertEqual(w.last_action,'restart')
        self.f.screen('dungeon_restart',{'dungeon':'death','difficulty':'hard','repeat':'30'},6)
        self.assertEqual(w.last_action,'start')
        self.f.screen('running',finish,8)
        self.assertEqual(w.last_action,'close_repeat_world')
        self.f.screen('dungeon_home',{},10)
        w.world_cycle.finish_dungeon_service.assert_called()
        self.assertEqual(w.store.usage(w.id,w.period()),(0,0))

    def test_world_arena_service_folds_without_charge_when_energy_is_insufficient(self):
        # Since 2026-11-08 an enabled recharge buys 300 first (test_rta_dungeon_recharge);
        # with recharge disabled the service still folds without any purchase.
        from types import SimpleNamespace
        from unittest.mock import Mock
        w = self.w
        w.account['recharge']['enabled'] = False
        w.rec.profile['size'] = [32,32]
        w.rec.profile['actions']['close_repeat_world'] = [28,3]
        service = {'at':time.time(),'phase':'settling'}
        w.world_cycle = SimpleNamespace(active=True, task={'dungeon_service':service},save=Mock())
        finish = {'dungeon':'death','difficulty':'hard','battle_supported':True,'energy':'0','energy_shortage':'true'}
        self.f.screen('finished',finish,0)
        self.assertEqual(w.last_action,'open_sell')
        self.f.screen('sell_select',{'targets':'0'},2)
        self.f.screen('finished',finish,4)
        self.assertEqual(w.last_action,'close_repeat_world')
        self.assertEqual(service['phase'],'folding')
        self.assertEqual(w.store.usage(w.id,w.period()),(0,0))

    def test_pending_purchase_never_repeats_during_background_service(self):
        self.prepare();self.t.task['service']='settling'
        oid=self.w.store.begin(self.w.id,'purchase',self.w.period(),90,1,90);self.w.operation=oid
        self.assertFalse(self.t.tick(self.step('purchase_done',{'completed':True}),2))
        self.assertTrue(self.t.tick(self.step('tower_battle',{'floor':57,'repeat_complete_xy':[43,135]}),4))
        self.assertEqual(self.f.adb.taps,[])

    def test_background_end_to_end_sale_charge_restart_then_same_trial(self):
        self.w.rec.profile['size']=[32,32]
        self.prepare();self.t.task['service']='settling'
        self.f.screen('finished',{'energy':'18'},0)
        self.assertEqual(self.w.last_action,'open_sell') # Sell before recharge.
        self.f.screen('sell_select',{'targets':'1'},2)
        self.f.screen('sell_confirm',{'sale_confirmed':True},4)
        self.f.screen('sold',{'energy':'18'},6)
        self.f.screen('sell_select',{'targets':'0'},8)
        self.f.screen('sold',{'energy':'18'},10)
        self.assertEqual(self.w.last_action,'open_charge')
        self.f.screen('charge_method',{},12)
        shop={'energy':'18','balance':'500','product':'III','gain':'300','price':'90'}
        self.f.screen('shop',shop,14)
        self.f.screen('purchase_confirm',shop,16)
        self.f.screen('purchase_done',{'completed':True},18)
        self.f.screen('shop',{'energy':'318'},20)
        self.f.screen('sold',{'energy':'318'},22)
        self.f.screen('sell_select',{'targets':'0'},24)
        self.f.screen('sold',{'energy':'318'},26)
        self.f.screen('restart',{'repeat':'30'},28)
        self.f.screen('running',{'energy':'318'},30)
        self.f.screen('tower_battle',{'floor':58},32)
        self.assertFalse(self.w.paused.is_set())
        self.assertNotIn('service',self.t.task)
        self.assertEqual(self.t.task['current_floor'],58)
        self.assertEqual(self.w.store.usage(self.w.id,self.w.period()),(1,90))
        self.assertFalse(self.w.store.unresolved(self.w.id))
        kinds=self.w.store.db.execute("SELECT kind,count(*) FROM operations GROUP BY kind").fetchall()
        self.assertEqual(dict(kinds),{'sale':1,'purchase':1})

    def test_graceful_pause_stops_new_batch_and_latches_at_home(self):
        self.prepare();completed=[]
        self.w.start_remote('pause','pause',lambda *a:completed.append(a))
        self.assertFalse(self.w.paused.is_set());self.assertTrue(self.t.task['stop_requested'])
        self.t.tick(self.step('tower_summary',{'mode':'normal','cleared_floor':60}),4)
        self.assertEqual(self.w.last_action,'tower_finish_mode')
        self.assertFalse(self.t.task['inflight'])
        self.t.tick(self.step('dungeon_home',{'menu':'basic'}),6)
        self.w.activity.tick(self.step('dungeon_home',{'menu':'basic'}),8)
        self.assertTrue(self.w.paused.is_set());self.assertEqual(completed[0][1],'succeeded')

    def test_emergency_blocks_graceful_inputs(self):
        self.w.start_remote('pause','pause',lambda *a:None);self.w.emergency.set()
        self.w.activity.tick(self.step('dungeon_map'),4)
        self.assertEqual(self.f.adb.taps,[])

    def test_resume_reconciles_saved_dungeon_change(self):
        self.w.store.flag(self.w.id,'dungeon_change_pending','dragon');self.w.pause('user_pause')
        self.w.resume()
        self.assertFalse(self.w.paused.is_set());self.assertEqual(self.w.remote_ticket['action'],'dungeon:dragon')
        self.assertEqual(self.w.remote_ticket['phase'],'requested')
        self.assertEqual(self.f.adb.taps,[])

    def test_mode_specific_buttons_all_accounts(self):
        from swmanager.channel_menu import account_branch,actions as visible_actions
        for n in (1,2,3):
            replies=[r for r in visible_actions(account_branch(n,'시험의탑')) if '시험의탑' in r['messageText']]
            self.assertLessEqual(len(replies),6)
            actions=[parse_command(r['messageText'])[1] for r in replies]
            self.assertEqual(actions,['tower:both','tower:hard','tower:normal','tower:stop'])

    def test_local_text_parser_does_not_infer_mode_or_floor(self):
        self.assertEqual(parse('시험의 탑 - 87층','preparation'),{'floor':87})
        self.assertEqual(parse('시험의 탑 87층 (Hard)','result'),{'cleared_floor':87,'mode':'hard'})
        self.assertEqual(parse('Stage 77','stage'),{'floor':77})
        for text in ('시험의 탑 60층','Stage 101','Stage 11 Stage 12'):
            self.assertIsNone(parse(text,'stage' if 'Stage' in text else 'result'))

    def test_unreadable_result_digit_does_not_strand_common_reward_flow(self):
        self.prepare()
        proof={'mode':'normal','trial_title_verified':True,'continue_xy':[496,491]}
        self.t.tick(self.step('tower_result',proof),2)
        self.assertEqual(self.f.adb.taps,[])
        self.t.tick(self.step('tower_result',proof),8)
        self.assertEqual(self.w.last_action,'tower_collect_result')
        self.assertEqual(self.t.task['cleared'],{}) # Not guessed from the batch target.
        self.t.tick(self.step('tower_chest',proof),10)
        self.t.tick(self.step('tower_loot'),12)
        self.t.tick(self.step('tower_summary',{**proof,'next_available':True}),14)
        self.assertEqual(self.w.last_action,'tower_next_floor')
        self.t.tick(self.step('tower_preparation',{'floor':61,'team_count':5,'auto_progress':True}),16)
        self.assertEqual(self.t.task['cleared'],{'normal':60})
        self.assertEqual(self.t.task['batch_end'],70)

    def test_manual_background_overlay_after_restart_returns_to_trial(self):
        self.prepare()
        self.t.tick(self.step('running'),4)
        self.assertEqual(self.w.last_action,'tower_fold_dungeon')
        self.t.tick(self.step('tower_preparation',{'floor':61,'team_count':5,'auto_progress':True}),6)
        self.assertEqual(self.t.task['batch_start'],61)
        self.assertEqual(self.t.task['cleared'],{'normal':60})

    def test_different_monsters_and_star_colors(self):
        root=Path(__file__).resolve().parents[1]
        rec=Recognizer(root/'profiles/account2.json').tower
        im=Image.open(root/'profiles/templates/tower/preparation_normal_61.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        # Star palettes can be yellow or white; monster portraits are untouched.
        import numpy as np
        a=np.array(im)
        for x,y in ((110,104),(211,104),(313,104),(160,212),(263,212)):
            roi=a[y:y+20,x:x+80];pink=(roi[:,:,0]>130)&(roi[:,:,2]>90)&(roi[:,:,1]<roi[:,:,0]*.8);roi[pink]=[240,230,210]
        self.assertEqual(rec.facts(Image.fromarray(a))['team_count'],5)
        a[126:180,110:188]=0
        self.assertEqual(rec.facts(Image.fromarray(a))['team_count'],4)

    def test_selected_home_deselect_uses_only_empty_grass(self):
        import numpy as np
        root=Path(__file__).resolve().parents[1]
        arena=Recognizer(root/'profiles/account2.json').arena
        a=np.zeros((562,1000,3),dtype='uint8')
        color=np.median(arena.clear_ground,axis=(0,1))+15
        a[366:430,162:226]=color
        self.assertEqual(arena.locate_ground(Image.fromarray(a)),[194,398])
        a[366:430:4,162:226:4]=[230,20,20] # Object edges cannot be a deselection target.
        self.assertIsNone(arena.locate_ground(Image.fromarray(a)))
