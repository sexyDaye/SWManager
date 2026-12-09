import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw
from tests import test_safety
from swmanager.vision import Observation,Recognizer
from swmanager.tower_text import parse
from tests import test_windows_input
from swmanager.windows_input import WindowsInputError
# 2026-11-18: crystal spending is off by default; these purchase-flow tests verify the
# safety rules of the explicit re-enable route (see tests/_crystal_legacy.py).
from _crystal_legacy import setUpModule, tearDownModule

ROOT=Path(__file__).resolve().parents[1]

class ExplorationFlow(unittest.TestCase):
    def setUp(self):
        self.fx=test_safety.SafetyTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.w=self.fx.w;self.c=self.w.exploration_cycle;self.now=10
        self.fx.rec.profile['size']=[1000,562]
        self.c.begin()

    def step(self,state,facts=None):
        self.now+=3;self.w.streak=2
        o=Observation(state,facts or {},{})
        self.fx.rec.observation=o
        self.c.tick(o,self.now)
        return self.w.last_action

    def test_claim_sale_audit_and_insufficient_funds_returns_home(self):
        self.assertEqual(self.step('exploration_result_closed',{'xy':[335,303]}),'claim_exploration')
        self.step('exploration_loot',{'xy':[790,491],'sold_verified':False})
        self.step('exploration_selection',{'xy':[668,494],'targets':1})
        self.step('exploration_sale_confirm',{'xy':[414,341]})
        self.assertEqual(len(self.fx.store.unresolved('a1')),1)
        self.step('exploration_loot_sold',{'xy':[790,491],'sold_verified':True})
        self.step('exploration_selection',{'xy':[668,494],'targets':0})
        self.assertFalse(self.fx.store.unresolved('a1'))
        self.step('exploration_loot_sold',{'xy':[790,491],'sold_verified':True})
        self.step('exploration_result_open',{'xy':[534,487]})
        self.step('exploration_preparation',{'xy':[652,483],'eight_selected':True})
        self.step('exploration_charge',{'xy':[409,350]})
        self.step('exploration_shop',{'xy':[830,389],'product':'IV','gain':500,'price':150,'energy':22,'balance':40})
        self.assertEqual(self.w.last_action,'close_exploration_shop')
        self.step('exploration_preparation',{'xy':[652,483],'eight_selected':True})
        self.step('exploration_result_open',{'xy':[534,487]})
        self.step('dungeon_home',{'energy':22,'wings':0})
        self.assertEqual(self.w.reason,'exploration_funds_wait')
        self.assertFalse(self.c.active)
        self.assertEqual(self.fx.store.usage('a1','persistent-session'),(0,0))

    def test_iv_purchase_own_ledger_once_then_verified_running(self):
        shop={'xy':[830,389],'product':'IV','gain':500,'price':150,'energy':22,'balance':400}
        self.step('exploration_shop',shop)
        purchase=dict(shop,xy=[414,344])
        self.step('exploration_purchase',purchase)
        oid=self.c.task['operation'];count=len(self.fx.adb.taps)
        self.step('exploration_purchase',purchase)
        self.assertEqual(len(self.fx.adb.taps),count)
        self.assertEqual(self.fx.store.purchase_context(oid)['gain'],500)
        self.assertEqual(self.fx.store.usage('a1','exploration:'+self.c.task['id']),(1,150))
        self.step('purchase_done',{'completed':True})
        self.assertFalse(self.fx.store.unresolved('a1'))
        self.assertEqual(self.fx.store.usage('a1','persistent-session'),(0,0))
        self.step('exploration_shop',dict(shop,energy=522,balance=250))
        self.step('exploration_preparation',{'xy':[652,483],'eight_selected':True})
        count=len(self.fx.adb.taps)
        self.step('exploration_preparation',{'xy':[652,483],'eight_selected':True})
        self.assertEqual(len(self.fx.adb.taps),count)
        self.step('exploration_running',{'xy':[933,81],'remaining_seconds':28790})
        self.step('dungeon_home')
        self.assertFalse(self.c.active);self.assertTrue(self.c.task['running'])

    def test_recharge_has_no_reserve_beyond_actual_price_before_selection_and_confirmation(self):
        shop={'xy':[830,389],'product':'IV','gain':500,'price':150,'energy':22,'balance':149}
        self.assertEqual(self.step('exploration_shop',shop),'close_exploration_shop')
        self.c.begin()
        self.assertEqual(self.step('exploration_shop',dict(shop,balance=150)),
                         'select_exploration_product_iv')
        purchase=dict(shop,xy=[414,344])
        self.assertEqual(self.step('exploration_purchase',purchase),'cancel_exploration_purchase')
        self.assertFalse(self.fx.store.unresolved(self.w.id))
        self.c.begin()
        self.step('exploration_shop',dict(shop,balance=150))
        self.assertEqual(self.step('exploration_purchase',dict(purchase,balance=150)),
                         'confirm_exploration_purchase')
        self.assertEqual(len(self.fx.store.unresolved(self.w.id)),1)

    def test_chaos_exploration_hands_off_to_same_queued_dungeon(self):
        self.w.account['exploration']={'target':'chaos5'}
        ticket={'id':'death-command','action':'dungeon:death','phase':'requested','expires':310}
        self.w.remote_ticket=ticket
        self.c.task['sale_verified']=True
        self.assertEqual(self.step('exploration_result_open',{'xy':[534,487],
                         'choose_dungeon_xy':[134,487]}),'choose_exploration_dungeon')
        self.assertEqual(self.step('exploration_lobby',{'xy':[933,81],'raid_xy':[826,358]}),
                         'open_exploration_raid')
        taps=len(self.fx.adb.taps)
        self.step('exploration_raid_check')
        self.assertEqual(len(self.fx.adb.taps),taps)
        prep={'xy':[652,483],'raid':'chaos','difficulty':5,'hours':8,'cost':500,
              'eight_selected':False,'eight_xy':[800,394]}
        self.assertEqual(self.step('exploration_preparation',prep),'select_exploration_eight_hours')
        prep=dict(prep,eight_selected=True)
        self.assertEqual(self.step('exploration_preparation',prep),'close_exploration_preparation')
        lobby={'xy':[933,81],'raid_xy':[826,358],'energy_plus_xy':[601,133]}
        self.assertEqual(self.step('exploration_lobby',lobby),'open_exploration_charge')
        shop={'xy':[830,389],'product':'IV','gain':500,'price':150,'energy':510,'balance':200}
        self.assertEqual(self.step('exploration_shop',shop),'select_exploration_product_iv')
        self.assertEqual(self.step('exploration_purchase',dict(shop,xy=[414,344])),
                         'confirm_exploration_purchase')
        self.step('purchase_done',{'completed':True})
        self.step('exploration_shop',dict(shop,energy=1010,balance=50))
        self.assertEqual(self.step('exploration_lobby',lobby),'open_exploration_raid')
        self.assertEqual(self.step('exploration_preparation',prep),'start_exploration_eight_hours')
        self.assertEqual(self.step('exploration_running',{'xy':[933,81],'remaining_seconds':28790}),
                         'fold_exploration_running')
        self.step('dungeon_home',{'menu':'repeat'})
        self.assertFalse(self.c.active)
        self.assertIs(self.w.remote_ticket,ticket)
        self.assertGreater(ticket['expires'],310)

    def test_exploration_funds_wait_does_not_block_queued_dungeon(self):
        ticket={'id':'death-command','action':'dungeon:death','phase':'requested','expires':310}
        self.w.remote_ticket=ticket
        self.c.task.update(phase='exit',funds_wait=True)
        self.step('dungeon_home',{'energy':22,'wings':0,'exploration_balance':149})
        self.assertFalse(self.c.active)
        self.assertFalse(self.w.paused.is_set())
        self.assertIs(self.w.remote_ticket,ticket)
        o=Observation('dungeon_home',{'energy':22,'wings':0,'exploration_balance':149},{})
        self.assertFalse(self.c.tick(o,self.now+3))

    def test_wrong_or_unowned_purchase_never_confirms(self):
        for state in ('exploration_wrong_purchase','exploration_unowned_purchase','exploration_purchase'):
            self.step(state,{'xy':[587,344],'price':90,'gain':300,'balance':400,'energy':22})
            self.assertFalse(self.fx.store.unresolved('a1'))
            self.assertNotEqual(self.w.last_action,'confirm_exploration_purchase')

    def test_sale_requires_sold_and_reopened_zero_selection(self):
        self.w.last_action='sell_exploration_runes'
        self.step('exploration_sale_confirm',{'xy':[414,341]})
        self.step('exploration_selection',{'xy':[668,494],'targets':0})
        self.assertEqual(self.w.reason,'exploration_sale_unverified')
        self.assertTrue(self.fx.store.unresolved('a1'))

    def test_manual_stop_and_changed_frame_forbid_purchase(self):
        f={'xy':[830,389],'product':'IV','gain':500,'price':150,'energy':22,'balance':400}
        self.w.emergency.set();self.step('exploration_shop',f)
        self.assertFalse(self.fx.adb.taps);self.w.emergency.clear()
        with patch.object(self.fx.rec,'recognize',return_value=Observation('unknown',{},{})):
            self.step('exploration_shop',f)
        self.assertFalse(self.fx.adb.taps);self.assertFalse(self.c.task.get('product_verified'))

    def test_pause_transition_closes_preparation_without_start(self):
        self.w.activity.task={'enabled':True,'goal':'pause'}
        self.step('exploration_preparation',{'xy':[652,483],'eight_selected':True})
        self.assertEqual(self.w.last_action,'close_exploration_preparation')

    def test_unstarted_claim_yields_five_to_ten_wings_without_click(self):
        for wings in range(11):
            self.c.begin();o=Observation('dungeon_home',{'wings':wings,'menu':'basic','facility_button':None},{})
            self.fx.rec.observation=o
            self.assertEqual(self.c.release_for_arena(o),wings>=5)
            self.assertEqual(self.c.active,wings<5)
        self.assertFalse(self.fx.adb.taps)

    def test_claim_yield_preserves_financial_and_start_intents(self):
        o=Observation('dungeon_home',{'wings':10},{})
        self.fx.rec.observation=o
        for key in ('operation','start_sent','purchase_sent','product_verified','sale_verified'):
            self.c.begin();self.c.task[key]=True
            self.assertFalse(self.c.release_for_arena(o),key)
        self.c.begin();self.w.emergency.set();self.assertFalse(self.c.release_for_arena(o))
        self.w.emergency.clear();self.fx.store.flag('a1','manual_pause',True)
        self.assertFalse(self.c.release_for_arena(o));self.fx.store.flag('a1','manual_pause',False)
        self.fx.rec.observation=Observation('unknown',{},{});self.assertFalse(self.c.release_for_arena(o))
        self.assertFalse(self.fx.adb.taps)

    def test_stale_claim_recovers_on_verified_normal_repeat_completion(self):
        o=Observation('finished',{'dungeon':'dragon','battle_supported':True,'difficulty':'hard'}, {})
        self.fx.rec.observation=o;self.c.task['unknown_since']=time.time()-1000
        self.w.pause('exploration_screen_unverified')
        self.assertTrue(self.c.recover(o));self.assertFalse(self.w.paused.is_set())
        self.assertFalse(self.c.active);self.assertEqual(self.c.task['suspended_by'],'normal_repeat')
        self.assertFalse(self.fx.adb.taps);self.assertFalse(self.fx.store.unresolved(self.w.id))

    def test_repeat_handoff_preserves_purchase_sale_and_issued_start(self):
        o=Observation('finished',{'dungeon':'dragon','battle_supported':True},{})
        self.fx.rec.observation=o
        for key in ('operation','operation_kind','start_sent','purchase_sent','product_verified','sale_verified'):
            self.c.begin();self.c.task[key]=True
            self.assertFalse(self.c.release_for_repeat(o),key);self.assertTrue(self.c.active)
        self.assertFalse(self.fx.adb.taps)

    def test_repeat_handoff_requires_matching_fresh_supported_dungeon(self):
        o=Observation('finished',{'dungeon':'dragon','battle_supported':True},{})
        self.fx.rec.observation=Observation('exploration_result_closed',{}, {})
        self.assertFalse(self.c.release_for_repeat(o))
        for state,facts in [('tower_result',{'dungeon':'dragon','battle_supported':True}),
            ('finished',{'dungeon':'dragon','battle_supported':False}),('finished',{'dungeon':'unknown','battle_supported':True})]:
            self.fx.rec.observation=Observation(state,facts,{})
            self.assertFalse(self.c.release_for_repeat(self.fx.rec.observation))
        self.assertTrue(self.c.active);self.assertFalse(self.fx.adb.taps)

    def test_repeat_handoff_does_not_override_manual_stop(self):
        o=Observation('finished',{'dungeon':'dragon','battle_supported':True},{})
        self.fx.rec.observation=o;self.fx.store.flag(self.w.id,'manual_pause','user_pause')
        self.assertFalse(self.c.release_for_repeat(o));self.assertTrue(self.c.active)

    def test_world_map_claim_recovers_for_arena_without_reacquiring(self):
        o=Observation('dungeon_map',{'wings':6,'arena_layout':'arena_world',
            'arena_action':'arena_building','arena_xy':[104,138],'world_return_xy':[948,520]}, {})
        self.fx.rec.observation=o
        self.c.task['unknown_since']=time.time()-1000
        self.w.pause('exploration_screen_unverified')
        self.assertTrue(self.c.recover(o));self.assertFalse(self.w.paused.is_set())
        self.assertFalse(self.c.active);self.assertEqual(self.c.task['suspended_by'],'arena')
        self.w.arena_cycle.phase='probe'
        self.assertFalse(self.c.tick(o,20));self.assertFalse(self.fx.adb.taps)

    def test_world_map_release_requires_verified_route_and_preserves_owned_intents(self):
        facts={'wings':6,'arena_layout':'arena_world','arena_action':'arena_building','world_return_xy':[948,520]}
        for missing in ('arena_layout','arena_action','world_return_xy'):
            self.c.begin();f=dict(facts);f.pop(missing)
            o=Observation('dungeon_map',f,{});self.fx.rec.observation=o
            self.assertFalse(self.c.release_for_arena(o),missing)
        for key in ('operation','start_sent','purchase_sent','product_verified','sale_verified'):
            self.c.begin();self.c.task[key]=True
            o=Observation('dungeon_map',facts,{});self.fx.rec.observation=o
            self.assertFalse(self.c.release_for_arena(o),key)

    def test_paused_claim_recovers_and_cannot_reacquire_during_arena(self):
        self.w.pause('exploration_screen_unverified')
        o=Observation('dungeon_home',{'wings':10,'exploration_complete':True},{})
        self.fx.rec.observation=o
        self.assertTrue(self.c.recover(o));self.assertFalse(self.w.paused.is_set())
        self.w.arena_cycle.phase='drain'
        self.assertFalse(self.c.tick(o,10));self.assertFalse(self.c.active)
        self.assertFalse(self.fx.adb.taps)

    def test_old_timeout_cannot_pause_first_home_frame_before_arena_yield(self):
        self.c.task['unknown_since']=time.time()-1000;self.w.streak=1
        o=Observation('dungeon_home',{'wings':10,'menu':'basic','facility_button':None},{})
        self.fx.rec.observation=o
        self.assertFalse(self.c.tick(o,10));self.assertFalse(self.c.active)
        self.assertFalse(self.w.paused.is_set());self.assertFalse(self.fx.adb.taps)

    def test_purchase_ack_needs_owned_context_after_restart(self):
        f={'xy':[830,389],'product':'IV','gain':500,'price':150,'energy':22,'balance':400}
        self.step('exploration_shop',f);self.step('exploration_purchase',dict(f,xy=[414,344]))
        self.assertFalse(self.c.recover(Observation('shop',{},{})))
        self.w.emergency.set()
        self.assertFalse(self.c.recover(Observation('purchase_done',{'completed':True},{})))
        self.w.emergency.clear()
        self.assertTrue(self.c.recover(Observation('purchase_done',{'completed':True},{})))
        self.assertFalse(self.fx.store.unresolved('a1'))

    def test_funds_recovery_requires_two_observations_and_manual_stop_wins(self):
        self.c.task.update(enabled=False,funds_wait=True);self.c.save()
        self.w.pause('exploration_funds_wait');self.w.next_recovery_check=0
        self.fx.rec.observation=Observation('dungeon_home',{'energy':22,'wings':0,'exploration_balance':400},{})
        self.w.check_recovery(100)
        self.assertTrue(self.w.paused.is_set())
        self.w.check_recovery(101)
        self.assertFalse(self.w.paused.is_set())
        self.w.pause('exploration_funds_wait');self.fx.store.flag('a1','manual_pause',True)
        self.w.check_recovery(200);self.w.check_recovery(201)
        self.assertTrue(self.w.paused.is_set())

class ExplorationImages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=Recognizer(ROOT/'profiles/account1.json');cls.v=cls.r.exploration;cls.v.enabled=True

    def test_original_walkthrough_multi_size(self):
        cases={'purchase':'purchase','wrong_purchase':'wrong_purchase','result_closed':'result_closed',
               'result_open':'result_open','loot':'loot','sold':'loot_sold','selection':'selection',
               'sale_confirm':'sale_confirm','preparation':'preparation','charge':'charge','shop':'shop'}
        for name,state in cases.items():
            for width in (800,937,1000,1002,1280,1920):
                with self.subTest(name=name,width=width):
                    raw=Image.open(self.v.root/(name+'.png')).convert('RGB').resize((width,round(width*.562)))
                    f=self.v.facts(raw,raw.resize((1000,562)))
                    self.assertEqual(f.get('state'),'exploration_'+state)
                    if name in {'purchase','wrong_purchase','shop'}:self.assertEqual(f.get('balance'),40)

    def test_november_chaos_scout_screenshot_path(self):
        root=ROOT/'qa-native/scout-20261104'
        v=self.v;v.raid_target=True
        try:
            for name,state in {'closed':'result_closed','loot':'loot','selection':'selection',
                   'confirm':'sale_confirm','warning':'sale_warning','warning-checked':'sale_warning',
                   'sold':'loot_sold','opened':'result_open','duration':'duration','running':'running_loading'}.items():
                with Image.open(root/(name+'.png')) as im:
                    o=self.r.recognize(im.convert('RGB'))
                self.assertEqual(o.state,'exploration_'+state,name)
                if name=='duration':
                    self.assertEqual((o.facts['hours'],o.facts['cost'],o.facts['eight_selected']),(8,450,True))
                if name=='opened':
                    self.assertEqual((o.facts['raid'],o.facts['difficulty'],o.facts['hours']),('chaos',5,8))
            with Image.open(root/'home.png') as im:
                self.assertTrue(self.r.recognize(im.convert('RGB')).facts.get('exploration_complete'))
            with Image.open(root/'account1-home.png') as im:
                for size in (im.size,(1280,720),(1920,1080)):
                    self.assertTrue(self.r.recognize(im.convert('RGB').resize(size)).facts.get('exploration_complete'),size)
            with Image.open(root/'timer.png') as im:
                self.assertFalse(self.r.recognize(im.convert('RGB')).facts.get('exploration_complete'))
        finally:v.raid_target=False

    def test_price_digit_change_rejected_even_when_background_matches(self):
        im=Image.open(self.v.root/'purchase.png').convert('RGB')
        self.assertTrue(self.v.exact_label(im,'purchase',[369,202,415,233]))
        ImageDraw.Draw(im).rectangle((386,208,395,223),fill=(75,45,30))
        self.assertFalse(self.v.exact_label(im,'purchase',[369,202,415,233]))
        self.assertNotEqual(self.v.facts(im,im).get('state'),'exploration_purchase')

    def test_private_screens_cannot_take_over_ordinary_purchase(self):
        self.v.enabled=False
        try:
            im=Image.open(self.v.root/'wrong_purchase.png').convert('RGB')
            self.assertFalse(self.v.facts(im,im))
            im=Image.open(self.v.root/'purchase.png').convert('RGB')
            self.assertEqual(self.v.facts(im,im)['state'],'exploration_unowned_purchase')
        finally:self.v.enabled=True

    def test_orange_complete_is_exploration_not_30_battle(self):
        for width in (800,1000,1280,1920):
            im=Image.open(self.v.root/'home.png').convert('RGB').resize((width,round(width*.562)))
            o=self.r.recognize(im)
            self.assertTrue(o.facts.get('exploration_complete'),(width,o.state,o.facts))
            self.assertFalse(o.facts.get('dungeon_complete'))

    def test_running_countdown_excludes_results_and_purchase(self):
        self.assertEqual(parse('탐색 전투 진행 중 남은 시간 07:59:59','exploration_running'),{'remaining_seconds':28799})
        for text in ('탐색 전투 결과 08:00:00 종료되었습니다','탐색 전투 남은 시간 09:00:00',
                     '탐색 전투 남은 시간 07:59:59 06:01:03','탐색 전투 구매 08:00:00'):
            self.assertIsNone(parse(text,'exploration_running'))

    def test_async_running_proof_survives_fresh_input_recheck(self):
        from concurrent.futures import Future
        im=Image.new('RGB',(1000,562),(60,40,25))
        source=Image.open(self.v.root/'result_closed.png').convert('RGB')
        im.paste(source.crop((67,64,208,103)),(67,64))
        self.v.running_job=Future();self.v.running_job.set_result({'remaining_seconds':28790})
        self.v.running_job_at=time.monotonic()
        with patch('swmanager.tower_text.SLOTS') as slots:
            slots.acquire.return_value=False
            first=self.v.facts(im,im);second=self.v.facts(im,im)
        self.assertEqual(first,second);self.assertEqual(first.get('state'),'exploration_running')
        self.v.running_result={}

class ExplorationCarousel(unittest.TestCase):
    def fixture(self):
        f=test_windows_input.WindowsMouseTests();f.setUp();return f

    def test_drag_single_down_and_always_releases_on_interruption(self):
        for gate in ('none','f8','focus','obscured'):
            f=self.fixture();f.device.capture()
            def interrupt():
                if f.desktop.downs and gate=='f8':f.desktop.f8=True
                elif f.desktop.downs and gate=='focus':f.desktop.active=99
                elif f.desktop.downs and gate=='obscured':f.desktop.blocked=True
            f.desktop.move_hook=interrupt
            with patch('swmanager.windows_input.time.sleep'):
                if gate=='none':f.device.drag([800,250],[460,250])
                else:
                    with self.assertRaises(WindowsInputError):f.device.drag([800,250],[460,250])
            self.assertEqual((f.desktop.downs,f.desktop.ups),(1,1),gate)
            with self.assertRaisesRegex(WindowsInputError,'fresh_capture'):f.device.drag([800,250],[460,250])

    def test_invalid_end_and_obscured_path_never_press_down(self):
        for end in ([-1,250],[1300,250],[True,250]):
            f=self.fixture();f.device.capture()
            with self.assertRaises(WindowsInputError):f.device.drag([800,250],end)
            self.assertEqual(f.desktop.downs,0)

