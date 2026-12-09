from unittest.mock import patch
import unittest
from pathlib import Path
from PIL import Image
from swmanager.raid import RaidVision,transition as raid_transition
from swmanager.vision import Recognizer,Observation
from swmanager.remote import parse_command,command_label
from swmanager.dungeons import transition,menu,label
from swmanager.channel_menu import actions,account_branch
from swmanager.reports import readable_summary
from unittest.mock import Mock
from tests import test_safety

ROOT=Path(__file__).resolve().parents[1]
QA=ROOT/'qa-native/raid-20261022'

class RaidTests(unittest.TestCase):
    def fixture(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        f.w.remote_ticket={'id':'raid-test','action':'dungeon:raid','phase':'requested','callback':lambda *a:None}
        return f

    def test_kakao_commands_and_both_menu_paths(self):
        for n in (1,2,3):
            for command in ('레이드','이계 레이드 5단계 30회 시작','레이드 30판 변경'):
                self.assertEqual(parse_command(f'{n}번 {command}'),(f'account{n}','dungeon:raid'))
            for reply in (menu(str(n)),account_branch(str(n),'전투')):
                matches=[a for a in actions(reply) if '레이드' in a['label']]
                self.assertEqual(len(matches),1)
                self.assertEqual(parse_command(matches[0]['messageText']),(f'account{n}','dungeon:raid'))
        for command in ('2번 레이드 4단계','1번 레이드 10회','4번 레이드'):
            with self.assertRaises(ValueError):parse_command(command)
        self.assertEqual(command_label('dungeon:raid'),'레이드 5단계 30회')
        self.assertNotIn('심연',label('raid'))

    def test_actual_entry_screens_on_both_accounts_and_scales(self):
        expected={'world':('dungeon_world',None),'difficulty-one':('dungeon_list','other'),
                  'difficulty-five':('dungeon_list','5'),'difficulty-options':('dungeon_list',None),
                  'preparation-10':('restart','5'),'preparation-30':('restart','5')}
        for account in (1,2):
            r=Recognizer(ROOT/f'profiles/account{account}.json')
            for name,(state,difficulty) in expected.items():
                im=Image.open(QA/(name+'.png')).convert('RGB')
                for size in (im.size,(1000,562),(1280,720),(1920,1080)):
                    o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                    self.assertEqual(o.state,state,(account,name,size))
                    if difficulty:self.assertEqual(o.facts.get('difficulty'),difficulty,(name,size))
                    if name.startswith('preparation'):self.assertEqual(o.facts['repeat'],name[-2:])

    def test_wrong_or_obscured_stage_and_checkbox_never_start(self):
        r=RaidVision(ROOT/'profiles')
        im=Image.open(QA/'preparation-30.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        for key in ('prep_title','prep_five','prep_checked','prep_cost30'):
            bad=im.copy();bad.paste((0,0,0),tuple(r.specs[key]['roi']))
            facts=r.facts(bad)
            if facts:
                o=Observation(facts.pop('state'),facts,{})
                result=raid_transition(None,o,'raid')
                self.assertTrue(result is None or result[0]!='raid_start',key)
            else:self.assertEqual(facts,{})
        im=Image.open(QA/'difficulty-one.png').convert('RGB')
        facts=r.facts(im);o=Observation(facts.pop('state'),facts,{})
        self.assertEqual(raid_transition(None,o,'raid')[0],'raid_difficulty')

    def test_route_changes_and_exact_stage_before_start(self):
        f=self.fixture();w=f.w
        for state,facts,action in [
            ('dungeon_world',{'raid_available':True},'raid_open'),
            ('dungeon_list',{'raid_screen':'options'},'raid_choose_five'),
            ('dungeon_list',{'raid_screen':'difficulty','difficulty':'5'},'raid_enter'),
            ('restart',{'raid_screen':'preparation','dungeon':'raid','difficulty':'5','repeat':'10'},'raid_repeat_30'),
            ('restart',{'raid_screen':'preparation','dungeon':'raid','difficulty':'5','repeat':'30'},'raid_start')]:
            self.assertEqual(transition(w,Observation(state,facts,{}))[0],action)
        self.assertEqual(transition(w,Observation('dungeon_world',{},{})),('wait',None))
        with self.assertRaises(ValueError):transition(w,Observation('restart',{'raid_screen':'preparation','dungeon':'raid','difficulty':'4','repeat':'30'},{}))
        w.remote_ticket['action']='dungeon:dragon'
        self.assertEqual(transition(w,Observation('dungeon_list',{'raid_screen':'difficulty'},{}))[0],'raid_close')

    def test_verified_existing_run_adopted_and_success_requires_actual_raid(self):
        f=self.fixture();w=f.w;w.progress={'count':3,'total':30}
        self.assertIsNone(transition(w,Observation('running',{'dungeon':'raid','difficulty':'5'},{})))
        self.assertIsNone(w.remote_ticket);self.assertEqual(w.store.flag(w.id,'dungeon'),'raid')
        w.remote_ticket={'id':'new','action':'dungeon:raid','phase':'started','callback':lambda *a:None}
        self.assertEqual(transition(w,Observation('running',{},{})),('wait',None))
        self.assertIsNone(transition(w,Observation('running',{'dungeon':'raid','difficulty':'5'},{})))
        self.assertIsNone(w.remote_ticket)

    @patch('swmanager.crystal_policy.allowed', lambda cfg: True)  # 2026-11-18 legacy purchase route (crystals re-enabled)
    def test_shared_charge_sale_and_restart_contract(self):
        f=self.fixture();w=f.w;w.remote_ticket=None
        w.rec.profile.update(actions={'raid_start':[22,22],'raid_repeat_30':[21,20]})
        self.assertEqual(w.plan(Observation('running',{'energy':'99','dungeon':'raid'},{}))[0],'open_charge')
        self.assertEqual(w.plan(Observation('finished',{'energy':'500','dungeon':'raid'},{}))[0],'open_sell')
        self.assertEqual(w.plan(Observation('restart',{'dungeon':'raid','raid_screen':'preparation','difficulty':'5','repeat':'30'},{}))[0],'raid_start')
        w.rec.navigation=type('Nav',(),{'specs':{'x':True}})()
        with self.assertRaises(ValueError):w.plan(Observation('restart',{'dungeon':'raid','difficulty':'4','repeat':'30'},{}))

    def test_sale_audit_then_next_raid_30_starts_once(self):
        f=self.fixture();w=f.w;w.remote_ticket=None
        f.rec.profile['actions']['raid_start']=[22,22]
        raid={'dungeon':'raid','difficulty':'5','battle_supported':True,'energy':'500'}
        f.screen('finished',dict(raid,count='30',total='30'))
        f.screen('sell_select',{'targets':'1'},1)
        f.screen('sell_confirm',{'sale_confirmed':True},2)
        self.assertEqual(len(w.store.unresolved(w.id)),1)
        f.screen('sold',raid,3)
        f.screen('sell_select',{'targets':'0'},3.5)
        f.screen('sold',raid,3.8)
        f.screen('restart',{'dungeon':'raid','difficulty':'5','repeat':'30','raid_screen':'preparation'},4)
        self.assertEqual(w.last_action,'raid_start');self.assertEqual(w.restarts,1)
        self.assertEqual(w.store.unresolved(w.id),[])
        count=len(f.adb.taps)
        f.screen('running',raid,5);w.tick(6)
        self.assertEqual(len(f.adb.taps),count)

    def test_open_sale_parks_own_pointer_to_avoid_next_cancel_hover(self):
        f=self.fixture();w=f.w;w.remote_ticket=None
        f.adb.park_pointer=Mock(return_value=True)
        f.screen('finished',{'energy':'500'})
        self.assertEqual(w.last_action,'open_sell');f.adb.park_pointer.assert_called_once()

    def test_actual_raid_selection_has_verified_targets_without_invented_count(self):
        im=Image.open(QA/'selection-clear.png').convert('RGB')
        for account in (1,2):
            r=Recognizer(ROOT/f'profiles/account{account}.json')
            for size in (im.size,(1000,562),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'sell_select',(account,size))
                self.assertEqual(o.facts.get('targets'),'1') # Presence, not item total.

    def test_gem_grindstone_warning_requires_text_and_both_controls(self):
        im=Image.open(QA/'sale-after-confirm.png').convert('RGB')
        for account in (1,2):
            r=Recognizer(ROOT/f'profiles/account{account}.json')
            for size in (im.size,(1000,562),(1920,1080)):
                o=r.recognize(im.resize(size,Image.Resampling.LANCZOS))
                self.assertEqual(o.state,'sale_warning',(account,size))
                self.assertIs(o.facts.get('warning_confirmed'),True)
            for key in ('gem_warning_text','gem_warning_yes','gem_warning_no'):
                bad=im.resize((1000,562),Image.Resampling.LANCZOS)
                bad.paste((0,0,0),tuple(r.raid.specs[key]['roi']))
                self.assertNotEqual(r.recognize(bad).state,'sale_warning',key)

    def test_warning_is_owned_by_original_sale_and_not_replayed(self):
        f=self.fixture();w=f.w;w.remote_ticket=None
        warning={'warning_confirmed':True,'raid_warning':True}
        with self.assertRaises(ValueError):w.plan(Observation('sale_warning',warning,{}))
        f.rec.profile['actions']['confirm_sale_warning']=[14,20]
        f.screen('finished',{'energy':'500'},0)
        f.screen('sell_select',{'targets':'1'},1)
        f.screen('sell_confirm',{'sale_confirmed':True},2)
        oid=w.operation
        f.screen('sale_warning',warning,3)
        self.assertEqual(w.last_action,'confirm_sale_warning');self.assertEqual(w.operation,oid)
        count=len(f.adb.taps);f.screen('sale_warning',warning,3.5)
        self.assertEqual(len(f.adb.taps),count)
        f.screen('sold',{},4);f.screen('sell_select',{'targets':'0'},4.5)
        self.assertFalse(w.store.unresolved(w.id))

    def test_saved_raid_title_never_shows_abyss_hard(self):
        c=readable_summary({'id':'account2','state':'restart','dungeon':'raid','last_seen':100,'progress':{}},100)
        self.assertEqual(c['title'],'레이드 · 5단계');self.assertNotIn('심연',str(c))
        c=readable_summary({'id':'account2','state':'running','dungeon':'raid','last_seen':100,
                            'paused':True,'reason':'Insufficient crystals'},100)
        self.assertEqual(c['title'],'레이드 · 5단계')

    def test_automatic_wing_return_preserves_raid_but_explicit_arena_returns_dragon(self):
        f=self.fixture();w=f.w;w.remote_ticket=None
        w.store.flag(w.id,'dungeon','raid');w.store.flag(w.id,'arena_return_dragon',True)
        w.arena_cycle.return_dragon(10)
        self.assertIsNone(w.remote_ticket);self.assertFalse(w.store.flag(w.id,'arena_return_dragon'))
        w.arena_cycle.request={'id':'explicit','resume':'raid'};w.store.flag(w.id,'arena_return_dragon',True)
        w.arena_cycle.return_dragon(12)
        self.assertIsNone(w.remote_ticket)          # 2026-11-12: explicit Arena keeps the raid too

    def test_initial_home_recovery_uses_selected_raid(self):
        f=self.fixture();w=f.w;w.remote_ticket=None
        w.cfg['auto_initial_dragon']=True;w.store.flag(w.id,'dungeon','raid')
        w.rec.profile['size']=[32,32]
        for name in ('open_repeat','select_battle_facility','open_active_battle','return_home_map',
                     'close_magic_shop','cancel_preparation','close_map_list','open_cairos',
                     'choose_dragon','choose_hard','set_repeat_30','start'):
            f.rec.profile['actions'][name]=[20,21]
        # A verified world menu already has the Raid entry visible.
        f.rec.profile['actions']['raid_open']=[22,23]
        f.screen('dungeon_world',{'raid_available':True})
        self.assertEqual(w.remote_ticket['action'],'dungeon:raid')
        w.tick(.2) # The initial intent is created before a later fresh input frame.
        self.assertEqual(w.last_action,'raid_open')

class RaidEnergyReturnTests(unittest.TestCase):
    def test_energy_shortage_accepts_notice_and_uses_raid_exit(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.rec.profile['actions']['raid_cancel_preparation']=[972,20]
        w.rec.profile['size']=[1000,562]
        o=Observation('restart',{'dungeon':'raid','difficulty':'5','repeat':'30','raid_screen':'preparation'},{})
        self.assertIn('dungeon_energy_notice',raid_transition(w,o,'raid')[1])
        w.arena_cycle.energy_return=True
        w.arena_cycle.tap=Mock(return_value=True)
        self.assertTrue(w.arena_cycle.tick(o,20))
        args=w.arena_cycle.tap.call_args.args
        self.assertEqual(args[1],'raid_cancel_preparation')
        self.assertEqual(args[2],[972,20])

    def test_energy_return_shop_delegates_to_audited_balance_check(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.arena_cycle.energy_return=True
        o=Observation('shop',{'balance':'8','energy':'17','product':'III','price':'90','gain':'300'},{})
        self.assertFalse(w.arena_cycle.tick(o,20))
        self.assertEqual(w.plan(o)[0],'close_shop')
        self.assertTrue(w.crystal_blocked)
        self.assertTrue(w.arena_cycle.energy_return)

    def test_energy_return_closes_raid_difficulty_with_raid_button(self):
        f=test_safety.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.rec.profile['actions']['raid_close']=[972,20];w.rec.profile['size']=[1000,562]
        w.arena_cycle.energy_return=True;w.arena_cycle.tap=Mock(return_value=True)
        o=Observation('dungeon_list',{'dungeon':'raid','raid_screen':'difficulty'},{})
        self.assertTrue(w.arena_cycle.tick(o,20))
        self.assertEqual(w.arena_cycle.tap.call_args.args[1:3],('raid_close',[972,20]))
