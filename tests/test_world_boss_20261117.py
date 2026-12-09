"""Daily cap, every shortage position, transactional purchases, and shared controls."""
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch

import test_safety as safety
from swmanager.vision import Observation,Recognizer
from swmanager.world_boss import WorldBossCycle,day
from swmanager.remote import parse_command
from swmanager.world_boss_controls import start_all,start_worker,menu
from swmanager.reports import readable_summary
from PIL import Image
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule

ROOT=Path(__file__).resolve().parents[1]
QA=ROOT/'qa-native/world-boss-20261117'
SHOP={'energy':0,'balance':30,'product':'I','gain':100,'price':30,'product_xy':[385,390],'close_xy':[970,57]}
PROMPT={**SHOP,'yes_xy':[414,344],'close_xy':[586,344]}


class Policy(unittest.TestCase):
    def setUp(self):
        self.f=safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w;self.c=self.w.world_boss;self.clock=100
        self.w.rec.profile['size']=[32,32]
        self.w.arena_cycle.tap=Mock(return_value=True);self.w.streak=2
        self.w.cfg['recharge_min_crystals']=2000
        self.c.callback=Mock();self.reset()

    def reset(self):
        self.c.task={'enabled':True,'id':'boss-test-'+__import__('uuid').uuid4().hex,'day':day(),'phase':'entry','played':0,'started':time.time()}
        self.c.save();self.c.attempts={};self.c.last_input=-1e9

    def step(self,state,facts=None):
        o=Observation(state,facts or {},{});self.w.rec.observation=o;self.w.rec.changed=None
        self.w.streak=2;self.clock+=3
        return self.c.tick(o,self.clock)

    def names(self):return [call.args[1] for call in self.w.arena_cycle.tap.call_args_list]

    def prepare_start(self,remaining):
        self.step('wb_lobby',{'remaining':remaining,'start_xy':[769,403],'close_xy':[882,46]})
        self.step('wb_preparation',{'selected_count':0,'selected_verified':False,'auto_xy':[872,92],'start_xy':[891,391]})
        self.step('wb_preparation',{'selected_count':20,'selected_verified':True,'auto_xy':[872,92],'start_xy':[891,391]})

    def charge(self,balance=30):
        self.step('wb_shortage',{'shop_xy':[406,348],'close_xy':[742,157]})
        self.step('wb_shop',{**SHOP,'balance':balance})
        self.step('wb_purchase',{**PROMPT,'balance':balance})

    def test_three_runs_all_accounts_and_no_fourth_after_result_replay(self):
        for account in ('account1','account2','account3'):
            self.w.id=account;self.reset();self.w.arena_cycle.tap.reset_mock()
            for remaining in (3,2,1):
                self.prepare_start(remaining)
                self.step('wb_result',{'next_xy':[500,520]})
                self.step('wb_reward',{'next_xy':[500,514]})
                self.step('wb_result',{'next_xy':[500,520]})
                self.assertEqual(self.c.daily()['played'],4-remaining)
            self.step('wb_lobby',{'remaining':0,'close_xy':[882,46]})
            self.step('wb_lobby',{'remaining':0,'close_xy':[882,46]})
            self.step('wb_map',{'boss_xy':[734,293],'close_xy':[947,520]})
            self.step('dungeon_home')
            self.assertFalse(self.c.active);self.assertEqual(self.names().count('world_boss_start'),3)
            self.assertEqual(self.names().count('world_boss_auto_select'),3)

    def test_existing_one_or_two_runs_are_read_from_game(self):
        for remaining in (2,1):
            self.w.store.flag(self.w.id,'world_boss_daily',False);self.reset()
            self.prepare_start(remaining)
            self.assertEqual(self.c.daily()['played'],3-remaining)
            self.step('wb_result',{'next_xy':[500,520]})
            self.assertEqual(self.c.daily()['played'],4-remaining)

    def test_shortage_before_first_after_one_or_after_two_preserves_count(self):
        for played in (0,1,2):
            self.w.store.flag(self.w.id,'world_boss_daily',False);self.reset();self.c.credit(played)
            self.charge()
            oid=self.c.task['operation']
            self.assertEqual(self.w.store.purchase_context(oid)['price'],30)
            self.assertEqual(self.c.daily()['played'],played)
            self.step('wb_purchase',PROMPT)
            self.assertEqual(len(self.w.store.unresolved(self.w.id)),1)
            self.step('purchase_done',{'completed':'true'})
            self.step('wb_shop',{**SHOP,'energy':100,'balance':0})
            self.assertFalse(self.w.store.unresolved(self.w.id));self.assertIsNone(self.w.operation)
            self.assertEqual(self.c.daily()['played'],played)
            self.assertEqual(self.c.task['charges'],1)
            self.assertEqual(self.w.store.db.execute('select status from operations where id=?',(oid,)).fetchone()[0],'confirmed')

    def test_thirty_crystals_allowed_even_when_general_recharge_blocked(self):
        self.w.crystal_blocked=True
        self.charge(30)
        self.assertIn('world_boss_confirm_purchase',self.names())
        self.assertTrue(self.w.crystal_blocked);self.assertEqual(self.w.recharge_floor(),2000)

    def test_below_thirty_exits_without_purchase_and_preserves_remaining(self):
        self.c.credit(2)
        self.step('wb_shortage',{'shop_xy':[406,348]})
        self.step('wb_shop',{**SHOP,'balance':29})
        self.assertTrue(self.c.task['funds_wait'])
        self.assertEqual(self.c.daily()['played'],2)
        self.assertFalse(self.w.store.unresolved(self.w.id))
        self.assertNotIn('world_boss_confirm_purchase',self.names())

    def test_wrong_price_or_product_never_begins_transaction(self):
        for wrong in ({'price':60},{'gain':200},{'product':'III'}):
            self.w.paused.clear();self.reset();self.c.task['energy_detour']=True
            self.step('wb_shop',{**SHOP,**wrong})
            self.assertTrue(self.w.paused.is_set());self.assertFalse(self.w.store.unresolved(self.w.id))

    def test_unowned_confirmation_cannot_purchase(self):
        self.step('wb_purchase',PROMPT)
        self.assertTrue(self.w.paused.is_set());self.assertFalse(self.w.store.unresolved(self.w.id))

    def test_changed_fresh_screen_cannot_begin_purchase(self):
        self.step('wb_shortage',{'shop_xy':[406,348]});self.step('wb_shop',SHOP)
        o=Observation('wb_purchase',PROMPT,{})
        self.w.rec.observation=o;self.w.rec.changed=Observation('wb_purchase',{**PROMPT,'balance':29},{})
        self.w.rec.calls=1
        self.c.tick(o,self.clock+3)
        self.assertFalse(self.w.store.unresolved(self.w.id))

    def test_wrong_resource_delta_keeps_uncertain_purchase_without_replay(self):
        self.charge(100)
        oid=self.c.task['operation'];before=self.names().count('world_boss_confirm_purchase')
        self.c.task['financial_at']=time.time()-46
        self.step('wb_shop',{**SHOP,'balance':70,'energy':50})
        self.assertTrue(self.w.paused.is_set());self.assertEqual(self.c.task['operation'],oid)
        self.assertEqual(self.names().count('world_boss_confirm_purchase'),before)
        self.assertTrue(self.w.store.unresolved(self.w.id))

    def test_passive_regeneration_does_not_hide_an_exact_thirty_purchase(self):
        self.charge(100)
        self.step('wb_shop',{**SHOP,'balance':70,'energy':107})
        self.assertFalse(self.w.store.unresolved(self.w.id))
        self.assertEqual(self.c.task['charges'],1)

    def test_rejected_tap_rolls_back_only_unissued_purchase(self):
        self.step('wb_shortage',{'shop_xy':[406,348]});self.step('wb_shop',SHOP)
        self.w.arena_cycle.tap.return_value=False
        self.step('wb_purchase',PROMPT)
        self.assertFalse(self.w.store.unresolved(self.w.id));self.assertNotIn('operation',self.c.task)

    def test_unknown_input_exception_retains_transaction(self):
        self.step('wb_shortage',{'shop_xy':[406,348]});self.step('wb_shop',SHOP)
        self.w.arena_cycle.tap.side_effect=RuntimeError('unknown outcome')
        with self.assertRaises(RuntimeError):self.step('wb_purchase',PROMPT)
        self.assertTrue(self.w.store.unresolved(self.w.id));self.assertTrue(self.c.task['purchase_sent'])

    def test_auto_selection_must_be_observed_before_start(self):
        self.step('wb_lobby',{'remaining':3,'start_xy':[769,403]})
        self.step('wb_preparation',{'selected_verified':False,'auto_xy':[872,92],'start_xy':[891,391]})
        self.step('wb_preparation',{'selected_verified':False,'auto_xy':[872,92],'start_xy':[891,391]})
        self.assertNotIn('world_boss_start',self.names())

    def test_pending_start_not_replayed_when_preparation_lingers(self):
        self.prepare_start(3)
        self.step('wb_preparation',{'selected_verified':True,'auto_xy':[872,92],'start_xy':[891,391]})
        self.assertEqual(self.names().count('world_boss_start'),1)

    def test_explicit_shortage_proves_no_battle_started(self):
        self.prepare_start(3);self.assertTrue(self.c.task['start_pending'])
        self.step('wb_shortage',{'shop_xy':[406,348]})
        self.assertNotIn('start_pending',self.c.task);self.assertEqual(self.c.daily()['played'],0)

    def test_already_complete_closes_even_when_counter_temporarily_unreadable(self):
        self.c.credit(3);self.step('wb_lobby',{'close_xy':[882,46]})
        self.assertEqual(self.c.task['phase'],'return');self.assertNotIn('world_boss_open_prepare',self.names())

    def test_day_rollover_does_not_charge_completed_match_to_new_day(self):
        self.c.task['day']='2000-01-01'
        self.c.credit(3)
        self.assertEqual(self.c.daily()['played'],0)

    def test_emergency_blocks_all_world_boss_inputs(self):
        self.w.emergency.set();self.step('wb_lobby',{'remaining':3,'start_xy':[769,403]})
        self.w.arena_cycle.tap.assert_not_called()

    def test_stop_cannot_start_next_run(self):
        self.c.stop('stop',Mock());self.step('wb_lobby',{'remaining':2,'close_xy':[882,46],'start_xy':[769,403]})
        self.assertNotIn('world_boss_open_prepare',self.names())

    def test_unowned_manual_result_settles_then_reads_counter(self):
        self.step('wb_result',{'next_xy':[500,520]})
        self.assertEqual(self.c.daily()['played'],0)
        self.step('wb_lobby',{'remaining':2,'start_xy':[769,403]})
        self.assertEqual(self.c.daily()['played'],1)

    def test_same_rta_batch_is_restored_after_completion(self):
        world=Mock(task={'day':day(),'batch_request':{'id':'original','limit':30,'until_empty':True},'no_more_matches':True})
        self.w.world_cycle=world
        self.w.store.flag(self.w.id,'world_boss_return_world',{'batch_id':'original','day':day()})
        self.c.finish()
        self.assertEqual(world.task['batch_request']['id'],'original')
        self.assertTrue(world.task['enabled']);self.assertFalse(world.task['no_more_matches'])
        self.assertTrue(world.task['start_requested']['return_from_dungeon'])

    def test_completed_daily_request_cannot_interrupt_existing_rta(self):
        self.c.credit(3);self.c.task['enabled']=False
        world=Mock(active=True,task={'enabled':True,'batch_request':{'id':'keep'}})
        self.w.world_cycle=world;callback=Mock()
        self.w.start_remote('complete-again','world_boss',callback)
        world.stop_validation.assert_not_called()
        self.assertFalse(self.w.activity.active);self.w.arena_cycle.tap.assert_not_called()
        self.assertIn('3/3',callback.call_args.args[2])


class Handoff(unittest.TestCase):
    def setUp(self):
        self.f=safety.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.clock=100

    def account(self,n):
        self.f.store.flag('account'+str(n),'world_boss_task',False)
        self.w,_,_=self.f.worker('account'+str(n))
        self.w.rec.profile['size']=[32,32]
        self.w.rec.world_boss=SimpleNamespace(enabled=False)
        self.w.arena_cycle.tap=Mock(return_value=True)
        self.w.streak=2
        return self.w

    def request(self,state='dungeon_home',facts=None):
        self.w.rec.observation=Observation(state,facts or {},{})
        self.w.start_remote('handoff-'+self.w.id,'world_boss',Mock())
        self.assertTrue(self.w.activity.active)
        self.assertFalse(self.w.world_boss.active)

    def step(self,state,facts=None):
        o=Observation(state,facts or {},{});self.w.rec.observation=o
        self.w.streak=2;self.clock+=6
        return self.w.activity.tick(o,self.clock)

    def names(self):return [c.args[1] for c in self.w.arena_cycle.tap.call_args_list]

    def test_completed_in_game_with_no_saved_history_cannot_start(self):
        for n in (1,2,3):
            w=self.account(n);w.world_boss.start('already-done',Mock())
            o=Observation('wb_lobby',{'remaining':0,'start_xy':[769,403],'close_xy':[882,46]}, {})
            w.rec.observation=o;w.world_boss.tick(o,100)
            self.assertEqual(w.world_boss.daily()['played'],3)
            self.assertEqual(w.world_boss.task['phase'],'return')
            self.assertNotIn('world_boss_open_prepare',self.names())

    def test_each_account_plays_only_one_or_two_remaining_runs(self):
        for n in (1,2,3):
            for remaining in (1,2):
                self.f.store.flag('account'+str(n),'world_boss_daily',False)
                w=self.account(n);w.world_boss.start('remaining',Mock())
                def boss_step(state,facts):
                    o=Observation(state,facts,{});w.rec.observation=o;w.streak=2
                    self.clock+=3;w.world_boss.tick(o,self.clock)
                for left in range(remaining,0,-1):
                    boss_step('wb_lobby',{'remaining':left,'start_xy':[769,403]})
                    boss_step('wb_preparation',{'selected_count':0,'auto_xy':[872,92]})
                    boss_step('wb_preparation',{'selected_verified':True,'start_xy':[891,391]})
                    boss_step('wb_result',{'next_xy':[500,520]})
                    boss_step('wb_reward',{'next_xy':[500,514]})
                boss_step('wb_lobby',{'remaining':0,'close_xy':[882,46]})
                self.assertEqual(w.world_boss.daily()['played'],3)
                self.assertEqual(self.names().count('world_boss_start'),remaining)

    def test_home_and_map_requests_do_not_bypass_existing_trial_owner(self):
        for n in (1,2,3):
            w=self.account(n);w.tower_cycle.task={'enabled':True,'mode':'hard','target':'hard'}
            self.request('dungeon_map');self.assertTrue(w.tower_cycle.task['stop_requested'])
            self.step('dungeon_home');self.assertFalse(w.tower_cycle.active)
            self.step('dungeon_home');self.assertTrue(w.world_boss.active)

    def test_normal_arena_finishes_current_fight_and_leaves_without_next_rival(self):
        for n in (1,2,3):
            w=self.account(n);w.arena_cycle.set_phase('drain')
            self.request('arena_battle')
            self.step('arena_victory',{'arena_xy':[500,450]})
            self.step('arena_rivals');self.step('arena_lobby');self.step('dungeon_home')
            self.assertTrue(w.world_boss.active)
            self.assertIn('arena_reward',self.names());self.assertIn('arena_back',self.names())
            self.assertFalse(any('rival_fight' in s for s in self.names()))
            self.assertEqual(w.arena_cycle.phase,'')

    def test_dimension_arena_finishes_win_or_loss_without_spending_next_wing(self):
        for n in (1,2,3):
            for victory in (False,True):
                w=self.account(n);d=w.dimension_arena
                d.task={'enabled':True,'id':'darena','phase':'fight','in_battle':True,
                        'fought':2,'wins':1,'progress_at':time.time()}
                self.request('darena_battle')
                self.step('darena_battle',{'auto':False})
                self.step('darena_result',{'victory':victory})
                self.step('darena_lobby',{'darena_wings':10});self.step('dungeon_home')
                self.assertFalse(d.active);self.assertTrue(w.world_boss.active)
                self.assertEqual(d.task['fought'],3);self.assertEqual(d.task['wins'],1+victory)
                self.assertEqual(d.task['result'],'cancelled')
                self.assertIn('darena_back',self.names());self.assertNotIn('darena_fight',self.names())

    def test_dimension_arena_preparation_cancels_and_does_not_start(self):
        for n in (1,2,3):
            w=self.account(n);w.dimension_arena.request('old-arena',Mock())
            self.request('darena_prep');self.step('darena_prep')
            self.step('darena_list');self.step('darena_lobby',{'darena_wings':3})
            self.step('dungeon_home')
            self.assertTrue(w.world_boss.active)
            self.assertIn('darena_cancel_preparation',self.names());self.assertNotIn('darena_start',self.names())

    def test_dimension_arena_result_takes_precedence_over_stale_return_phase(self):
        w=self.account(1);d=w.dimension_arena
        d.task={'enabled':True,'id':'old','phase':'return','in_battle':True,'progress_at':time.time()}
        self.request('darena_result');self.step('darena_result',{'victory':False})
        self.assertIn('darena_result_close',self.names());self.assertEqual(d.task['fought'],1)

    def test_trial_waits_for_current_batch_then_closes_instead_of_next_batch(self):
        for n in (1,2,3):
            w=self.account(n);t=w.tower_cycle
            t.task={'enabled':True,'mode':'hard','target':'hard','phase':'battle','inflight':True,
                    'batch_start':11,'batch_end':20,'current_floor':14,'cleared':{'hard':13}}
            self.request('tower_battle')
            self.step('tower_battle',{'floor':15,'mode':'hard'})
            self.assertFalse(w.world_boss.active);self.assertEqual(t.task['current_floor'],15)
            self.step('tower_summary',{'cleared_floor':20,'mode':'hard'})
            self.step('tower_map',{'mode':'hard','ready_xy':[500,250]})
            self.step('dungeon_map',{'tower_back_xy':[949,514]})
            self.step('dungeon_home');self.step('dungeon_home')
            self.assertTrue(w.world_boss.active);self.assertFalse(t.active)
            self.assertIn('tower_finish_mode',self.names());self.assertNotIn('tower_next_floor',self.names())

    def test_trial_unpurchased_shop_closes_without_creating_purchase(self):
        for n in (1,2,3):
            w=self.account(n);w.tower_cycle.task={'enabled':True,'mode':'hard','energy_detour':True}
            self.request('shop');self.step('shop',{'energy':0,'balance':9999})
            self.assertEqual(self.names(),['close_shop']);self.assertFalse(w.store.unresolved(w.id))

    def test_running_dungeon_enters_audited_home_only_settlement_before_boss(self):
        for n in (1,2,3):
            w=self.account(n);self.request('running')
            self.assertFalse(self.step('running',{'dungeon':'death','difficulty':'hard'}))
            self.assertTrue(w.remote_ticket['home_only']);self.assertFalse(w.world_boss.active)
            self.assertFalse(self.step('sell_select',{'targets':'1'}))
            w.expected={'finished_no_sale'}
            self.step('finished');self.assertIn('close_repeat_world',self.names())
            self.step('dungeon_home');self.assertTrue(w.world_boss.active)
            self.assertIsNone(w.remote_ticket);self.assertNotIn('restart',self.names())

    def test_running_inferas_is_stopped_and_finished_result_is_settled(self):
        for n in (1,2,3):
            w=self.account(n);d=w.dimension_cycle
            d.task={'enabled':True,'regions':['inferath'],'index':0,'phase':'running','inflight':True}
            self.request('dimension_running')
            self.assertFalse(self.step('dimension_running',{'region':'inferath','stage':5}))
            self.assertTrue(w.remote_ticket['home_only']);self.assertTrue(d.task['user_stopped'])
            self.step('dimension_finished',{'region':'inferath','stage':5})
            self.assertTrue(d.exiting);self.assertFalse(d.task['sale_verified'])
            self.assertFalse(self.step('sell_select',{'targets':'1'}))
            d.task['sale_verified']=True
            self.step('dungeon_home');self.assertTrue(w.world_boss.active);self.assertFalse(d.active)

    def test_rta_request_preserves_original_batch_and_pending_match(self):
        for n in (1,2,3):
            w=self.account(n);controller={'budget':{'pending':'real-match','completed':12}}
            batch={'id':'original-batch','limit':30}
            w.world_cycle=Mock(active=True,task={'day':day(),'batch_request':batch,'controller':controller})
            self.request('world_arena_battle')
            w.world_cycle.stop_validation.assert_called_once()
            self.assertEqual(controller['budget'],{'pending':'real-match','completed':12})
            self.assertEqual(w.store.flag(w.id,'world_boss_return_world')['batch_id'],'original-batch')

    def test_worker_prioritizes_boss_transition_over_automatic_controllers(self):
        for n in (1,2,3):
            w=self.account(n);self.request('arena_lobby')
            w.dimension_cycle.consider_auto=Mock(side_effect=AssertionError('automatic Inferas stole navigation'))
            w.exploration_cycle.tick=Mock(side_effect=AssertionError('unrelated exploration stole navigation'))
            w.daily_cycle.tick_image=Mock(side_effect=AssertionError('automatic mission stole navigation'))
            w.rec.observation=Observation('arena_lobby',{},{});w.tick(self.clock)
            self.assertIn('arena_back',self.names());self.assertFalse(w.world_boss.active)

    def test_replacing_older_transition_still_stops_trial_before_boss(self):
        for n in (1,2,3):
            w=self.account(n)
            w.activity.request('older','arena',Mock())
            w.tower_cycle.task={'enabled':True,'mode':'hard'}
            self.request('tower_map')
            self.assertTrue(w.tower_cycle.task['stop_requested'])

    def test_pending_financial_operation_prevents_switching_all_accounts(self):
        for n in (1,2,3):
            w=self.account(n);w.operation=('existing-purchase','purchase')
            w.world_cycle=Mock(active=True,task={'enabled':True})
            with self.assertRaisesRegex(ValueError,'미확인'):
                self.request('dungeon_home')
            self.assertFalse(w.activity.active);self.assertFalse(w.world_boss.active)
            w.world_cycle.stop_validation.assert_not_called()
            w.arena_cycle.tap.assert_not_called()


class Controls(unittest.TestCase):
    def test_individual_parse_and_stop_all_accounts(self):
        for n in (1,2,3):
            self.assertEqual(parse_command(f'{n}번 월드보스 3판 시작'),(f'account{n}','world_boss'))
            self.assertEqual(parse_command(f'{n}번 월드보스 중지'),(f'account{n}','world_boss:stop'))

    def test_active_individual_request_is_not_started_twice(self):
        worker=SimpleNamespace(control=__import__('threading').RLock(),world_boss=SimpleNamespace(active=True),activity=SimpleNamespace(active=False),start_remote=Mock())
        self.assertEqual(start_worker(worker)[0],'existing');worker.start_remote.assert_not_called()

    def test_completed_individual_request_does_not_call_worker(self):
        worker=SimpleNamespace(control=__import__('threading').RLock(),world_boss=SimpleNamespace(active=False,daily=lambda:{'played':3}),activity=SimpleNamespace(active=False),start_remote=Mock())
        self.assertEqual(start_worker(worker)[0],'existing');worker.start_remote.assert_not_called()

    def test_batch_failure_is_independent_of_other_accounts(self):
        workers=[SimpleNamespace(id=f'account{n}',name=str(n),account={'summoner_name':str(n)}) for n in (1,2,3)]
        with patch('swmanager.world_boss_controls.start_worker',side_effect=[('accepted','ok'),ValueError('paused'),('accepted','ok')]):
            rows=start_all(SimpleNamespace(workers=workers))
        self.assertEqual([r['state'] for r in rows],['accepted','blocked','accepted'])

    def test_report_does_not_replace_boss_progress_with_energy_hold(self):
        s={'id':'account1','state':'wb_preparation','last_seen':time.time(),'energy_hold':True,
           'world_boss':{'enabled':True,'played':1,'phase':'prepare'},'world_boss_daily':{'day':day(),'played':1},'reason':'crystal_recharge_blocked'}
        c=readable_summary(s)
        self.assertEqual(c['title'],'월드보스');self.assertIn('1/3',c['headline']);self.assertNotEqual(c['headline'],'번개 회복 대기')


class NativeVision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recs=[Recognizer(ROOT/f'profiles/account{n}.json') for n in (1,2,3)]
        for r in cls.recs:r.world_boss.enabled=True

    def test_real_remaining_selection_and_thirty_product_all_profiles(self):
        for r in self.recs:
            for name,state,key,value in [('boss-entry.png','wb_lobby','remaining',3),
                ('boss-after-result-tap.png','wb_lobby','remaining',2),
                ('boss-preparation-actual.png','wb_preparation','selected_count',0),
                ('boss-auto-selected.png','wb_preparation','selected_count',20),
                ('boss-charge-shop.png','wb_shop','price',30),('boss-charge-confirm30.png','wb_purchase','price',30)]:
                with Image.open(QA/name) as raw:o=r.recognize(raw.convert('RGB'))
                self.assertEqual(o.state,state,(r.path,name,o));self.assertEqual(o.facts.get(key),value)

    def test_sixty_crystal_digits_cannot_match_thirty_confirmation(self):
        with Image.open(QA/'boss-charge-confirm30.png') as raw:im=raw.convert('RGB').resize((1000,562))
        with Image.open(ROOT/'profiles/templates/tower/charge_confirm60_20261115.png') as raw:wrong=raw.convert('RGB').resize((1000,562))
        im.paste(wrong.crop((375,207,409,230)),(375,207))
        for r in self.recs:
            self.assertNotEqual(r.world_boss.facts(im,im).get('state'),'wb_purchase')

    def test_three_digit_energy_and_four_digit_crystals_after_real_purchase(self):
        for name,energy,balance in [('charge-paid-account1.png',110,868),('charge-paid-account3.png',105,1709)]:
            for r in self.recs:
                with Image.open(QA/name) as raw:o=r.recognize(raw.convert('RGB'))
                self.assertEqual(o.state,'wb_shop');self.assertGreaterEqual(o.facts.get('energy',-1),energy)
                self.assertEqual(o.facts.get('balance'),balance)

    def test_result_is_read_across_different_monster_animation_backgrounds(self):
        for r in self.recs:
            for name in ('boss-result-stable.png','boss-result-oxjeol.png'):
                with Image.open(QA/name) as raw:o=r.recognize(raw.convert('RGB'))
                self.assertEqual(o.state,'wb_result',(r.path,name,o))

    def test_last_remaining_attempt_is_read_over_animated_boss_background(self):
        for r in self.recs:
            with Image.open(QA/'boss-lobby-remaining1.png') as raw:o=r.recognize(raw.convert('RGB'))
            self.assertEqual(o.state,'wb_lobby');self.assertEqual(o.facts.get('remaining'),1)

    def test_disabled_feature_cannot_claim_unowned_screens(self):
        r=self.recs[0];r.world_boss.enabled=False
        with Image.open(QA/'boss-entry.png') as raw:im=raw.convert('RGB')
        self.assertEqual(r.world_boss.facts(im,im.resize((1000,562))),{})
        r.world_boss.enabled=True


class QueueIntegration(unittest.TestCase):
    def setUp(self):
        import test_remote_and_images as fixture
        self.f=fixture.RemoteTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.commands=self.f.commands
        for n in (2,3):
            w,_,_=self.f.f.worker(f'account{n}');self.f.m.workers.append(w)

    def test_batch_and_individual_share_one_pending_request_per_account(self):
        self.commands.handle('kakao-owner','전체 월드보스 시작')
        self.commands.handle('local-dashboard','1번 월드보스 시작')
        rows=self.commands.db.execute("select account,action,status from commands").fetchall()
        self.assertEqual(len(rows),3)
        self.assertEqual({r[0] for r in rows},{'account1','account2','account3'})
        self.assertTrue(all(r[1:] == ('world_boss','queued') for r in rows))

    def test_individual_stop_cancels_only_that_accounts_queued_boss(self):
        self.commands.handle('owner','전체 월드보스 시작')
        self.commands.handle('owner','2번 월드보스 중지')
        rows=dict(self.commands.db.execute("select account,status from commands where action='world_boss'"))
        self.assertEqual(rows,{'account1':'queued','account2':'cancelled','account3':'queued'})

    def test_menu_queries_do_not_enqueue_or_buy(self):
        for n in (1,2,3):self.commands.handle('owner',f'{n}번 월드보스 메뉴')
        self.assertEqual(self.commands.db.execute('select count(*) from commands').fetchone()[0],0)
        self.assertFalse(self.f.f.adb.taps)

    def test_completed_batch_and_individual_are_read_only(self):
        for w in self.f.m.workers:
            w.store.flag(w.id,'world_boss_daily',{'day':day(),'played':3})
        reply=self.commands.handle('owner','전체 월드보스 시작')
        self.assertIn('3/3',str(reply))
        self.commands.handle('local-dashboard','1번 월드보스 시작')
        self.assertEqual(self.commands.db.execute('select count(*) from commands').fetchone()[0],0)
        self.assertFalse(self.f.f.adb.taps)


if __name__=='__main__':unittest.main()
