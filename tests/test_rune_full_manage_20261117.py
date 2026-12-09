import time,unittest
from pathlib import Path
from unittest.mock import Mock
from PIL import Image
import test_safety as fixture
from swmanager.vision import Recognizer,Observation
from swmanager import rune_inventory
from swmanager.reports import readable_summary,format_report

ROOT=Path(__file__).resolve().parents[1]

class InventoryManagement(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.now=100

    def account(self,n):
        self.w,self.adb,self.rec=self.f.worker('account'+str(n));w=self.w
        w.rec.profile['size']=[32,32]
        for name in ('close_repeat_world','cancel_preparation','return_home_map','close_map_list'):
            w.rec.profile['actions'][name]=[4,5]
        w.cfg['auto_initial_dragon']=True
        w.cfg['arena_rivals_enabled']=False
        w.cfg['recharge_min_crystals']=2000
        w.cfg['transition_timeout']=60
        return w

    def step(self,state,facts=None):
        self.rec.observation=Observation(state,facts or {},{})
        self.now+=3
        for i in range(4):self.w.tick(self.now+i*.1)

    def full(self,energy=350):
        self.step('finished',{'rune_full':'true','energy':str(energy),'dungeon':'dragon','difficulty':'hard'})

    def test_existing_selected_sale_finishes_before_home_no_restart_or_purchase(self):
        for n in (1,2,3):
            w=self.account(n);self.full()
            self.assertFalse(w.paused.is_set());self.assertEqual(w.last_action,'open_sell')
            self.step('sell_select',{'targets':'2'})
            self.step('sell_confirm',{'sale_confirmed':True})
            self.assertEqual(len(w.store.unresolved(w.id)),1)
            self.step('sold');self.step('sell_select',{'targets':'0'})
            self.assertFalse(w.store.unresolved(w.id))
            self.full();self.assertEqual(w.last_action,'close_repeat_world')
            self.step('dungeon_home',{'energy':350,'red_energy':500,'wings':0})
            self.assertEqual(rune_inventory.task(w)['phase'],'managed')
            self.assertIsNone(w.remote_ticket);self.assertFalse(w.paused.is_set())
            self.step('dungeon_home',{'energy':350,'red_energy':500,'wings':0})
            self.assertIsNone(w.remote_ticket);self.assertFalse(w.activity.active)
            actions=[s for _,s in w.history]
            self.assertNotIn('start',actions);self.assertNotIn('restart',actions)
            self.assertEqual(w.store.db.execute("select count(*) from operations where account=? and kind='purchase'",(w.id,)).fetchone()[0],0)

    def test_zero_selected_rewards_are_closed_even_when_energy_is_low(self):
        for n in (1,2,3):
            w=self.account(n);self.full(3)
            self.step('sell_select',{'targets':'0'})
            self.full(3);self.assertEqual(w.last_action,'close_repeat_world')
            self.step('dungeon_home',{'energy':3})
            self.assertTrue(rune_inventory.active(w));self.assertFalse(w.paused.is_set())
            self.assertFalse(w.store.unresolved(w.id))

    def test_home_management_survives_restart_and_manual_battle_is_release_proof(self):
        for n in (1,2,3):
            w=self.account(n)
            w.store.flag(w.id,rune_inventory.FLAG,{'enabled':True,'phase':'managed'})
            restored,_,_=self.f.worker(w.id)
            self.assertTrue(rune_inventory.active(restored))
            restored.streak=2
            rune_inventory.observe(restored,Observation('dungeon_home',{'energy':500},{}),10)
            self.assertTrue(rune_inventory.active(restored))
            rune_inventory.observe(restored,Observation('running',{'battle_supported':True,'dungeon':'dragon','difficulty':'hard'},{}),11)
            self.assertFalse(rune_inventory.active(restored))

    def test_paired_first_frame_latches_before_sale_and_changed_fresh_frame_does_not(self):
        for n in (1,2,3):
            w=self.account(n);w.cfg['paired_frame_confirmation']=True
            self.rec.observation=Observation('finished',{'rune_full':'true','energy':'350'}, {})
            w.tick(self.now+1)
            self.assertTrue(rune_inventory.active(w));self.assertTrue(w.activity.active)
            self.assertEqual(w.activity.task['goal'],rune_inventory.GOAL)
            w2,_,rec2=self.f.worker('changed'+str(n));w2.cfg['paired_frame_confirmation']=True;w2.streak=1
            full=Observation('finished',{'rune_full':'true'}, {})
            rec2.observation=Observation('shop',{}, {})
            rune_inventory.observe(w2,full,self.now+2)
            self.assertFalse(rune_inventory.active(w2));self.assertFalse(w2.activity.active)

    def test_arena_and_exploration_handlers_keep_running_while_automatic_dungeon_stays_blocked(self):
        for n in (1,2,3):
            w=self.account(n)
            w.store.flag(w.id,rune_inventory.FLAG,{'enabled':True,'phase':'managed'})
            w.exploration_cycle.tick=Mock(return_value=False)
            w.arena_cycle.tick=Mock(return_value=False)
            w.dimension_cycle.consider_auto=Mock(side_effect=AssertionError('Inferas must not restart'))
            self.step('dungeon_home',{'energy':500,'red_energy':500,'wings':10})
            self.assertTrue(w.exploration_cycle.tick.called);self.assertTrue(w.arena_cycle.tick.called)
            self.assertIsNone(w.remote_ticket)

    def test_manual_emergency_observe_and_pending_transactions_keep_guards(self):
        for n in (1,2,3):
            for guard in ('manual','emergency','observe','purchase'):
                w=self.account(str(n)+guard);w.streak=2
                if guard=='manual':w.store.flag(w.id,'manual_pause',True)
                elif guard=='emergency':w.emergency.set()
                elif guard=='observe':w.cfg['mode']='observe'
                else:w.operation=w.store.begin(w.id,'purchase',w.period(),cost=90,max_count=2,max_cost=180)
                rune_inventory.observe(w,Observation('finished',{'rune_full':'true'},{}),10)
                self.assertFalse(w.activity.active)
                self.assertEqual(self.adb.taps,[])
                if guard=='purchase':self.assertEqual(len(w.store.unresolved(w.id)),1)
                w.emergency.clear();w.cfg['mode']='live'

class NativeAndStatus(unittest.TestCase):
    def test_observed_siege_victory_returns_to_existing_overlay_handler(self):
        from swmanager.dungeons import Navigation
        nav=Navigation(ROOT/'profiles')
        with Image.open(ROOT/'qa-native/rune-full-manage-20261117/siege-account3.png') as raw:im=raw.convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        self.assertEqual(nav.facts(im,promotion_only=True).get('overlay'),'siege_attack_result')
        for box in ([320,220,680,270],[378,282,624,307],[408,349,452,386]):
            missing=im.copy();missing.paste((15,15,15),box)
            self.assertNotEqual(nav.facts(missing,promotion_only=True).get('overlay'),'siege_attack_result')

    def test_current_and_prior_full_results_all_profiles(self):
        shots=[ROOT/'qa-native/rune-full-manage-20261117/before-account2.png',
               ROOT/'evidence/rune-full-20261109/account2-rune-full.png']
        for n in (1,2,3):
            r=Recognizer(ROOT/f'profiles/account{n}.json')
            for shot in shots:
                with Image.open(shot) as raw:o=r.recognize(raw.convert('RGB'))
                self.assertEqual(o.state,'finished');self.assertIn(o.facts['rune_full'],(True,'true','1'))
            with Image.open(ROOT/'qa-native/rune-full-manage-20261117/after-sale-account2.png') as raw:o=r.recognize(raw.convert('RGB'))
            self.assertEqual(o.state,'sold');self.assertIn(o.facts['rune_full'],(True,'true','1'))

    def test_hold_status_does_not_hide_real_arena_or_exploration(self):
        for n in (1,2,3):
            s=dict(id='account'+str(n),state='dungeon_home',last_seen=time.time(),
                   rune_inventory_hold={'enabled':True,'phase':'managed'},energy_hold=True)
            c=readable_summary(s)
            self.assertEqual(c['title'],'룬 공간 대기');self.assertIn('아레나·탐색 관리',c['headline'])
            self.assertIn('룬 공간 대기',format_report([s]))
            s['blessing_mode']={'enabled':True,'phase':'running','target':'dragon'}
            self.assertIn('축복 소진 보류',readable_summary(s)['detail'])
            s.update(state='arena_battle',arena_phase='drain')
            self.assertIn('아레나',readable_summary(s)['title'])
            s.update(state='exploration_running',arena_phase='',exploration={'enabled':True})
            self.assertIn('탐색',readable_summary(s)['title'])

if __name__=='__main__':unittest.main()
