"""Challenge separation, exact match quota and real screen contracts."""
import json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
from rta_challenge.session import Session
from rta_challenge.runtime import ChallengeVision,Planner,acknowledged,point
from swmanager.skill_catalog import SkillPlanner,UnitState
from swmanager.world_arena_screen import SkillPanel,normalized,SKILL_BOXES
from swmanager.world_arena_adapter import WorldScreenAdapter
from swmanager.linked_skills import prepare_twin_angels,observed_form
from rta_local.device import DeviceError,InputUncertain,expired_before_send
from rta_challenge.notices import classify

ROOT=Path(__file__).resolve().parents[1]

class SessionTests(unittest.TestCase):
    def test_one_life_loss_resets_to_three_without_resetting_total_matches(self):
        s=Session(self.path,'account2');s.reserve(lives=1)
        self.assertFalse(s.reconcile_lives(3,False))
        self.assertTrue(s.reconcile_lives(3,True));self.assertFalse(s.reconcile_lives(3,True))
        self.assertEqual(s.data['matches'][0]['source'],'verified_life_reset')
        s.lobby();s.reserve(lives=3);self.assertEqual(len(s.data['matches']),1)
        self.assertTrue(s.reconcile_lives(2));self.assertEqual(len(s.data['matches']),2)
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'challenge.json'
    def test_thirty_individual_matches_all_accounts_and_no_extra_queue(self):
        for account in ('account1','account2','account3'):
            s=Session(self.path.parent/(account+'.json'),account,30)
            for n in range(30):
                s.reserve();self.assertTrue(s.settle('defeat' if n%3==0 else 'victory'))
                self.assertFalse(s.settle('defeat' if n%3==0 else 'victory'))
                s.lobby()
            self.assertTrue(s.complete)
            with self.assertRaises(ValueError):s.reserve()
            self.assertEqual(len(s.data['matches']),30)
    def test_account_limit_and_result_conflicts(self):
        s=Session(self.path,'account2');s.reserve();s.settle('victory')
        with self.assertRaises(ValueError):s.settle('defeat')
        with self.assertRaises(ValueError):Session(self.path,'account1')
        with self.assertRaises(ValueError):Session(self.path,'account2',1)
        for limit in (0,31,True):
            with self.assertRaises(ValueError):Session(self.path,'account2',limit)
    def test_missing_result_never_implicitly_counts(self):
        s=Session(self.path,'account2');s.reserve()
        with self.assertRaises(ValueError):s.lobby()
        self.assertEqual(s.data['matches'],[])
        self.assertIsNotNone(Session(self.path,'account2').data['current'])
    def test_attempt_limit_is_separate_from_match_count_and_midnight(self):
        s=Session(self.path,'account2')
        with patch('rta_challenge.session.day',return_value='2026-11-18'):
            for n in range(10):s.note_attempt(10-n)
            with self.assertRaises(ValueError):s.note_attempt(1)
        with patch('rta_challenge.session.day',return_value='2026-11-19'):s.note_attempt(10)
        self.assertEqual(len(s.data['matches']),0)

class ScreenTests(unittest.TestCase):
    def test_actual_buttonless_run_end_is_separate_from_result_and_win_count(self):
        from PIL import ImageDraw
        v=ChallengeVision(ROOT);source=Image.open(ROOT/'profiles/templates/challenge/run-end-reference.png').convert('RGB')
        for size in ((1000,562),(1920,1080),(1408,792),(1280,720)):
            f=v.run_end(source.resize(size));self.assertIsNotNone(f)
            self.assertEqual(f['stage'],'challenge_run_end');self.assertEqual(f['result'],'defeat')
            self.assertIn('close_run_end',f['controls']);self.assertNotIn('confirm',f['controls'])
        varied=source.copy();ImageDraw.Draw(varied).rectangle((456,298,540,343),fill='black')
        self.assertIsNotNone(v.run_end(varied))
        for name in ('result-defeat-reference.png','lobby-reference.png'):
            self.assertIsNone(v.run_end(Image.open(ROOT/'profiles/templates/challenge'/name)))
        self.assertIsNone(v.run_end(Image.open(ROOT/'qa-native/challenge-20261118/ban-user-frame.png')))
        native=Image.open(ROOT/'data-runtime/challenge/evidence/account2/2026-11-18/1795005608215056700-1.jpg')
        self.assertIsNotNone(v.run_end(native),'Direct MuMu antialiasing must also match, beyond the attachment replay')
    def test_ban_intent_is_fixed_despite_new_opponent_identities_and_after_confirm(self):
        planner_api=SimpleNamespace(leader_candidates=lambda opponents,ids:[o for o in opponents if o in ids])
        reader=SimpleNamespace(controller=SimpleNamespace(planner=planner_api,data={}))
        session=SimpleNamespace(data={});p=Planner(reader,session)
        f={'verified':True,'own_turn':True,'stage':'ban','match_id':'m','opponent':['puppeteer','chow'],
           'monster_ids':{'chow':'16611'},'controls':{},'selected_ban':None,'confirm_enabled':True}
        self.assertEqual(p.choose(f),('ban','chow'))
        f['monster_ids']={'puppeteer':'27214','chow':'16611'}
        self.assertEqual(p.choose(f),('ban','chow'))
        f['selected_ban']='chow';self.assertEqual(p.choose(f),('confirm_ban',None))
        session.data['ban_confirm_sent']='m';f['selected_ban']=None
        self.assertIsNone(p.choose(f))
        f['match_id']='next';self.assertEqual(p.choose(f),('ban','puppeteer'))
    def test_end_notice_has_its_own_ocr_title_and_confirm_position(self):
        def line(text,x,y,w=150):return {'text':text,'words':[{'x':x,'y':y,'width':w,'height':30}]}
        lines=[line('챌린지 배틀 종료',350,180,280),line('3번 패배하여 도전이 종료되었습니다',270,260,460),line('확인',460,390,80)]
        f=classify(lines);self.assertEqual(f['stage'],'challenge_end_notice')
        self.assertEqual(f['controls']['confirm_end_notice'],[500,405])
        self.assertIsNone(classify([line('챌린지 종료',0,20),line('확인',460,390,80)]))
        self.assertIsNone(classify([line('알림',350,180),line('확인',460,390,80)]))
        self.assertEqual(classify([line('챌린지 도전 횟수를 모두 사용했습니다',270,260,460)])['stage'],'challenge_exhausted')
    def test_only_explicit_no_input_expiry_is_retryable_in_shared_dispatcher(self):
        from unittest.mock import Mock
        from swmanager.world_arena_runtime import GuardedDispatcher
        from swmanager.world_arena import Action
        for account in ('account1','account2','account3'):
            d=GuardedDispatcher(lambda:None,lambda p:True,lambda:1.,lambda:False)
            d.checked=Mock(side_effect=DeviceError('Device frame expired; no input sent'))
            self.assertFalse(d(Action('skill',1,'t'),{'account':account}))
            self.assertEqual(d.last_attempt['outcome'],'rejected');self.assertIs(d.last_attempt['sent'],False)
            d.checked=Mock(side_effect=InputUncertain('Device frame expired; no input sent'))
            with self.assertRaises(InputUncertain):d(Action('skill',1,'t'),{'account':account})
        self.assertFalse(expired_before_send(RuntimeError('Device frame expired; no input sent')))
    def test_real_chow_basic_frame_uses_basic_and_keeps_upper_unavailable(self):
        p=json.loads((ROOT/'profiles/world-arena-challenge.json').read_text(encoding='utf8'))
        planner=SkillPlanner.load(ROOT/p['catalog']);panel=SkillPanel(planner.catalog,ROOT/p['skill_icons'],p['favorites'])
        f=panel.describe(normalized(Image.open(ROOT/'data-runtime/challenge/evidence/1795002894814098700-41.jpg')))
        self.assertTrue(f['verified']);self.assertEqual(f['actor_com2us_id'],'16611')
        self.assertTrue(f['ready_skills'][1085]);self.assertFalse(f['ready_skills'][1422]);self.assertFalse(f['ready_skills'][1095])
        d=planner.choose('16611',UnitState('16611',.5),[],[UnitState('e',.5)],f['ready_skills'])
        self.assertEqual(d.slot,1)
    def test_challenge_result_uses_own_panel_and_rejects_ranked_lobby(self):
        v=ChallengeVision(ROOT);im=Image.open(ROOT/'profiles/templates/challenge/result-defeat-reference.png').convert('RGB')
        for size in ((1920,1080),(1000,562)):
            f=v.result(im.resize(size));self.assertEqual(f['result'],'defeat')
        self.assertIsNone(v.result(Image.open(ROOT/'qa-native/challenge-20261118/current.png')))
        self.assertEqual(v.lobby(Image.open(ROOT/'qa-native/challenge-20261118/after-first.png'))['lives'],2)
    def test_confirmed_ban_wait_is_acknowledged_without_resending(self):
        p={'action':['confirm_ban',None],'stage_id':'ban','match_id':'m'}
        f={'verified':True,'stage':'ban','stage_id':'ban','match_id':'m','selected_ban':'opponent:0','confirm_enabled':False,'own_turn':False}
        self.assertTrue(acknowledged(p,f))
        f['verified']=False;self.assertFalse(acknowledged(p,f))
    def test_only_challenge_lobby_queues_scaled_native_control(self):
        v=ChallengeVision(ROOT)
        for size in ((1920,1080),(1408,792),(1000,562)):
            im=Image.open(ROOT/'qa-native/challenge-20261118/lobby.png').resize(size)
            f=v.lobby(im);self.assertIsNotNone(f)
            self.assertEqual(f['point'],[round(size[0]*.775),round(size[1]*480/562)])
        for name in ('current.png','pick.png','start.png'):
            self.assertIsNone(v.lobby(Image.open(ROOT/'qa-native/challenge-20261118'/name)))
    def test_supplied_pool_is_45_unique_known_with_skill_and_portrait_assets(self):
        p=json.loads((ROOT/'profiles/world-arena-challenge.json').read_text(encoding='utf8'))
        catalog=json.loads((ROOT/p['catalog']).read_text(encoding='utf8'))
        self.assertEqual(len(set(p['favorites'])),45)
        for mid in p['favorites']:
            self.assertTrue((ROOT/p['portraits'][mid]).exists())
            for sid in catalog['monsters'][mid]['skill_ids']:
                skill=catalog['skills'][str(sid)]
                self.assertTrue((ROOT/p['skill_icons']/skill['icon_filename']).exists())
    def test_random_pool_never_uses_ranked_favorites_or_opponent_pick(self):
        catalog={'monsters':{m:{'skill_ids':[]} for m in ('new1','new2','oldranked')},'skills':{}}
        reader=SimpleNamespace(controller=SimpleNamespace(planner=SimpleNamespace(catalog=catalog),data={}))
        planner=Planner(reader,None)
        f={'stage':'pick','verified':True,'own_turn':True,'available':['new1','new2'],'opponent':['new1'],'pick_count':1}
        self.assertEqual(planner.choose(f),('pick','new2'))
        f['tentative']=['new2'];f['confirm_enabled']=True
        self.assertEqual(planner.choose(f),('confirm_pick',None))
        f['verified']=False;self.assertIsNone(planner.choose(f))
    def test_target_needs_observed_selected_skill_and_same_turn(self):
        reader=SimpleNamespace(controller=SimpleNamespace(data={'selection':{'token':'m:turn:1','slot':3,'skill_id':123}}))
        f={'verified':True,'own_turn':True,'stage':'turn','stage_id':'turn:1','match_id':'m','selected_skill':1}
        self.assertIsNone(Planner(reader,None).choose(f))
        p={'action':['target','enemy:1'],'stage_id':'turn:1','match_id':'m'}
        self.assertFalse(acknowledged(p,f));f['stage_id']='turn:2';self.assertTrue(acknowledged(p,f))
        self.assertEqual(point({'controls':{'skill':{'3':[12,34]}}},('skill',3)),[12,34])

class SharedSkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw=json.loads((ROOT/'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))
        cls.planner=SkillPlanner(cls.raw)
    def test_twins_reciprocal_forms_are_bounded_and_raw_catalog_unchanged(self):
        c=self.planner.catalog
        for mid in ('29111','29112','29113','29114','29115'):
            self.assertEqual(len(c['monsters'][mid]['active_skill_ids']),6)
            self.assertEqual(len(self.raw['monsters'][mid]['active_skill_ids']),3)
            self.assertEqual(prepare_twin_angels(c)['monsters'][mid],c['monsters'][mid])
        self.assertIn('linked_skill',self.raw['skills']['4060']['review'])
        self.assertNotIn('linked_skill',c['skills']['4060']['review'])
        # Unrelated resources/forms remain guarded.
        for sid,s in self.raw['skills'].items():
            if 'special_resource_or_form' in s['review'] and not c['skills'][sid].get('linked_form'):
                self.assertIn('special_resource_or_form',c['skills'][sid]['review'])
    def test_water_horn_upper_and_basic_with_unknown_ally_cooldowns(self):
        p=self.planner;a=UnitState('29111',float('nan'));allies=[UnitState('ally:0',.97),UnitState('ally:1',1)]
        self.assertEqual(p.choose('29111',a,allies,[],{4055:True,4060:True}).skill_id,4060)
        self.assertEqual(p.choose('29111',a,allies,[],{4055:True,4060:False,4065:False}).skill_id,4055)
        self.assertIsNone(p.choose('29111',a,allies,[],{4055:False,4060:False,4065:False}))
        self.assertEqual(p.choose('29111',a,allies,[],{4055:True,4060:True},valid_targets={4055:set(),4060:{'ally:1'}}).target_id,'ally:1')
    def test_shot_form_only_uses_current_ready_icons_and_enemy_side(self):
        p=self.planner;a=UnitState('29111',float('nan'));enemy=[UnitState('enemy:0',.6)]
        self.assertEqual(p.choose('29111',a,[],enemy,{4070:True,4075:True,4080:False}).skill_id,4075)
        self.assertEqual(observed_form(p.catalog,{4055:True,4060:False}),'horn')
        self.assertEqual(observed_form(p.catalog,{4070:True,4075:False}),'shot')
        adapter=SimpleNamespace(controller=SimpleNamespace(planner=p))
        for ready,side in (({4055:True,4060:True},'ally'),({4070:True,4075:True},'enemy')):
            self.assertEqual(WorldScreenAdapter.selected_target_side(adapter,{'verified':True,'actor_com2us_id':'29111','selected_skill':1,'ready_skills':ready}),side)
    def test_real_anavel_two_cooldowns_identifies_actor_and_only_basic_ready(self):
        p=SkillPanel(self.raw,ROOT/'data-reference/swarfarm/icons/skills',['16111'])
        f=p.describe(normalized(Image.open(ROOT/'data-runtime/challenge/evidence/1795002129003251800-74.jpg')))
        self.assertTrue(f['verified']);self.assertEqual(f['actor_com2us_id'],'16111')
        self.assertTrue(f['ready_skills'][1142]);self.assertFalse(f['ready_skills'][1146]);self.assertFalse(f['ready_skills'][1152])
        a=UnitState('16111',float('nan'));enemy=[UnitState('enemy:0',.8)]
        self.assertEqual(self.planner.choose('16111',a,[],enemy,f['ready_skills']).slot,1)
    def test_two_shot_icons_identify_correct_twin_actor(self):
        panel=SkillPanel(self.raw,ROOT/'data-reference/swarfarm/icons/skills',['29111','29112'])
        im=Image.new('RGB',(1000,562))
        for sid,box in zip((4070,4075,4080),SKILL_BOXES):
            icon=Image.open(ROOT/'data-reference/swarfarm/icons/skills'/self.raw['skills'][str(sid)]['icon_filename']).convert('RGB')
            im.paste(icon.resize((box[2]-box[0],box[3]-box[1])),box[:2])
        f=panel.describe(normalized(im))
        self.assertTrue(f['verified']);self.assertEqual(f['actor_com2us_id'],'29111')
        self.assertEqual(set(f['ready_skills']),{4070,4075,4080})
    def test_normal_ranked_controller_all_accounts_uses_each_current_form(self):
        from rta_local.policy import LocalController
        for account in ('account1','account2','account3'):
            c=LocalController(account,['29111']+list('abcdefghi'),planner=self.planner);c.budget.reserve('m',30)
            for stage,ready,allies,enemies in (
                    ('turn:1',{4055:True,4060:True},[{'id':'a','hp':.97}],[]),
                    ('turn:2',{4070:True,4075:True},[],[{'id':'e','hp':.6}])):
                c.data['pending_action']=None
                f={'account':account,'verified':True,'captured_at':1.,'match_id':'m','stage':'turn','stage_id':stage,
                   'own_turn':True,'actor_id':'29111','actor_com2us_id':'29111','actor_state':{'id':'29111','hp':None},
                   'monster_identity_verified':True,'combat_state_verified':True,'allies':allies,'enemies':enemies,'ready_skills':ready}
                action=c.plan(f,1.);self.assertIsNotNone(action);self.assertEqual((action.kind,action.value),('skill',2))
    def test_actual_horn_to_shot_changes_logical_turn_for_all_accounts(self):
        from rta_local.runner import PolicyAdapter
        from swmanager.world_arena_live import WorldVision
        p=json.loads((ROOT/'profiles/world-arena-challenge.json').read_text(encoding='utf8'))
        horn=Image.open(ROOT/'data-runtime/challenge/evidence/1795002830486060900-7.jpg')
        shot=Image.open(ROOT/'data-runtime/challenge/evidence/1795002834519038300-10.jpg')
        for account in ('account1','account2','account3'):
            c=SimpleNamespace(favorites=p['favorites'],planner=self.planner,data={},budget=SimpleNamespace(data={'pending':{'id':'m'}}))
            reader=PolicyAdapter(account,c,WorldVision(ROOT/'profiles',{}),p,ROOT)
            reader.combat=True;reader.last_stage='animation'
            first=reader.describe(horn,1.);second=reader.describe(shot,1.1)
            self.assertEqual(first['actor_com2us_id'],'29112');self.assertEqual(second['actor_com2us_id'],'29112')
            self.assertNotEqual(first['stage_id'],second['stage_id'])

if __name__=='__main__':unittest.main()
