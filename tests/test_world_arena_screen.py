import copy
import json
import time
import unittest
from pathlib import Path
from unittest.mock import Mock
from PIL import Image
import numpy as np
from swmanager.skill_catalog import SkillPlanner
from swmanager.world_arena import Controller
from swmanager.world_arena_live import WorldVision
from swmanager.world_arena_adapter import WorldScreenAdapter,OWN,OPP
from swmanager.world_arena_screen import SkillPanel,ArrowTargets,normalized
from swmanager.vision import Recognizer

ROOT=Path(__file__).resolve().parents[1]


class ScreenContracts(unittest.TestCase):
    def test_ban_ring_on_red_portrait_is_acknowledged_before_confirm(self):
        from swmanager.world_arena_adapter import OPP_ALTERNATE
        a,_=self.adapter()
        image=Image.open(ROOT/'qa-native/world-arena-20261031/account1-ban-ring-red-portrait.png')
        im=normalized(image)
        for i,(x1,y1,x2,y2) in enumerate(OPP_ALTERNATE):
            self.assertEqual(a.red_mark(im[y1:y2,x1:x2]),i==1)
        p=json.loads((ROOT/'profiles/world-arena-account1.json').read_text(encoding='utf-8'))
        c=Controller('account1',p['favorites'],ban_priority=['opponent:1'],planner=self.planner);c.budget.reserve('red-ring',5)
        a=WorldScreenAdapter('account1',c,WorldVision(ROOT/'profiles',self.rec.energy_bank),p,ROOT)
        c.data['pending_action']={'kind':'ban','value':'opponent:1','token':'red-ring:ban:ban'}
        f=a.describe(image,time.monotonic())
        self.assertEqual(f['selected_ban'],'opponent:1')
        c.acknowledge('red-ring:ban:ban',True)
        self.assertEqual(c.plan(f,time.monotonic()).kind,'confirm_ban')
    def test_ban_ring_blink_keeps_only_the_recent_pending_choice(self):
        profile=json.loads((ROOT/'profiles/world-arena-account1.json').read_text(encoding='utf-8'))
        c=Controller('account1',profile['favorites'],planner=self.planner);c.budget.reserve('blink',8)
        a=WorldScreenAdapter('account1',c,WorldVision(ROOT/'profiles',self.rec.energy_bank),profile,ROOT)
        image=Image.open(ROOT/'qa-native/world-arena-20261031/account1-ban-ring-blink.jpg')
        f=a.describe(image,time.monotonic())
        self.assertEqual(f['selected_ban'],'opponent:3')
        c.data['pending_action']={'kind':'ban','value':'opponent:3'}
        a.red_mark=Mock(return_value=False)
        self.assertEqual(a.describe(image,time.monotonic())['selected_ban'],'opponent:3')
        c.data['pending_action']['value']='opponent:1'
        self.assertIsNone(a.describe(image,time.monotonic())['selected_ban'])
        c.data['pending_action']['value']='opponent:3'
        a.ban_confirm_cache=(*a.ban_confirm_cache[:3],time.monotonic()-1)
        self.assertIsNone(a.describe(image,time.monotonic())['selected_ban'])
    def test_large_cooldown_one_does_not_confuse_small_emulator_key_labels(self):
        panel=SkillPanel(self.planner.catalog,ROOT/'data-reference/swarfarm/icons/skills',['16115'])
        f=panel.describe(Image.open(ROOT/'qa-native/world-arena-20261031/account1-cooldown-one.jpg'))
        self.assertTrue(f['ready_skills'][1145])
        self.assertFalse(f['ready_skills'][1147]);self.assertFalse(f['ready_skills'][1155])
    def test_occluded_arrows_allow_only_current_enemy_hp_with_level_and_atb(self):
        image=Image.open(ROOT/'qa-native/world-arena-20261031/account1-covered-arrows-hp.jpg')
        units=ArrowTargets.visible_enemy_health(image)
        self.assertEqual(len(units),4)
        self.assertTrue(all(u['side']=='enemy' and u['point'][1]<240 for u in units))
        empty=Image.new('RGB',(1000,562));empty.paste((70,200,30),(270,80,355,90))
        self.assertEqual(ArrowTargets.visible_enemy_health(empty),[])
    def test_actual_lobby16_recovered_from_independent_numeric_masks(self):
        profile=json.loads((ROOT/'profiles/world-arena-account1.json').read_text(encoding='utf-8'))
        c=Controller('account1',profile['favorites'],planner=self.planner)
        a=WorldScreenAdapter('account1',c,WorldVision(ROOT/'profiles',self.rec.energy_bank),profile,ROOT)
        a.vision.facts=Mock(return_value={'stage':'lobby','wings':None})
        f=a.describe(Image.open(ROOT/'qa-native/world-arena-20261031/account1-lobby16.jpg'),time.monotonic())
        self.assertEqual((f['stage'],f['verified'],f['wings']),('lobby',True,16))
    def test_team_heal_confirms_on_visible_ally_arrow(self):
        saved=json.loads((ROOT/'qa-native/world-arena-20261031/account1-ally-care.json').read_text(encoding='utf-8'))
        for visible in (True,False):
            frame=copy.deepcopy(saved['frame']);now=time.monotonic();frame['captured_at']=now
            c=Controller('account1',self.profile['favorites'],planner=self.planner)
            c.budget.reserve(frame['match_id'],30)
            c.data['selection']=saved['controller']['selection']
            if not visible:frame['controls']['target']={}
            action=c.plan(frame,now)
            if visible:self.assertEqual((action.kind,action.value),('target','ally:1'))
            else:self.assertIsNone(action)
    def test_enemy_arrow_covered_by_timer_requires_remaining_arrow_and_hp(self):
        image=Image.open(ROOT/'qa-native/world-arena-20261031/account1-arrow-behind-timer.jpg').resize((1000,562))
        a=ArrowTargets(self.turn,self.profile['arrow_boxes'])
        found=a.describe(image)
        self.assertTrue(found);self.assertTrue(all(u['side']=='enemy' for u in found))
        empty=Image.new('RGB',(1000,562))
        for box in ((290,22,706,44),(240,70,370,100),(570,70,690,100)):
            empty.paste(image.crop(box),box[:2])
        self.assertEqual(a.describe(empty),[])
    def test_enemy_orange_timer_does_not_read_blue_sky_as_our_turn(self):
        for name in ('account1-enemy-orange-timer.jpg','account1-no-timer-animation.jpg'):
            a,c=self.adapter();a.combat=True
            image=Image.open(ROOT/'qa-native/world-arena-20261031'/name)
            f=a.describe(image,time.monotonic())
            self.assertEqual((f['stage'],f['verified'],f['own_turn']),('animation',True,False))
    def test_selected_gold_highlight_keeps_available_tian_lang_skill_ready(self):
        panel=SkillPanel(self.planner.catalog,ROOT/'data-reference/swarfarm/icons/skills',['21214'])
        f=panel.describe(Image.open(ROOT/'qa-native/world-arena-20261031/account1-selected-skill-highlight.jpg'))
        self.assertEqual(f['selected_skill'],2)
        self.assertTrue(f['ready_skills'][2134])
        self.assertFalse(f['ready_skills'][1466]) # Passive cannot become clickable.
    def test_selected_skill_occlusion_reuses_only_fresh_same_turn_target(self):
        profile=json.loads((ROOT/'profiles/world-arena-account1.json').read_text(encoding='utf-8'))
        c=Controller('account1',profile['favorites'],planner=self.planner);c.budget.reserve('occlusion',30)
        a=WorldScreenAdapter('account1',c,WorldVision(ROOT/'profiles',self.rec.energy_bank),profile,ROOT)
        a.combat=True;a.own_turn=True;a.turn_actor='16615';a.turn_number=17
        a.targets.describe=Mock(return_value=[])
        a.targets.visible_enemy_health=Mock(return_value=[])
        image=Image.open(ROOT/'qa-native/world-arena-20261031/account1-debuff-occlusion.jpg')
        target={'id':'enemy:0','side':'enemy','hp':.6,'affinity':'yellow','point':[782,180],'arrow':[782,40]}
        for key,age,expected in ((('occlusion',17,'16615',2,'enemy'),.1,True),(('occlusion',16,'16615',2,'enemy'),.1,False),
                                 (('occlusion',17,'16615',2,'enemy'),2,False),(('other',17,'16615',2,'enemy'),.1,False)):
            a.arrow_target_cache=(key,time.monotonic()-age,[target])
            f=a.describe(image,time.monotonic())
            self.assertEqual(bool(f['controls'].get('target')),expected)
    def test_account1_recorded_roster_is_read_and_ban_is_immediate(self):
        profile=json.loads((ROOT/'profiles/world-arena-account1.json').read_text(encoding='utf-8'))
        c=Controller('account1',profile['favorites'],planner=self.planner)
        c.budget.reserve('account1-contract',30)
        v=WorldVision(ROOT/'profiles',self.rec.energy_bank)
        a=WorldScreenAdapter('account1',c,v,profile,ROOT)
        image=Image.open(ROOT/'qa-native/world-arena-20261031/account1-match2-ban.jpg')
        now=time.monotonic();f=a.describe(image,now)
        self.assertEqual((f['stage'],f['verified']),('ban',True))
        self.assertEqual(c.plan(f,time.monotonic()).kind,'ban')
        image=Image.open(ROOT/'qa-native/world-arena-20261031/account1-match4-ban.jpg')
        f=a.describe(image,time.monotonic())
        self.assertEqual((f['stage'],f['verified']),('ban',True))
        self.assertEqual(len(a.final_roster),5)
        self.assertIn('16615',[r['id'] for r in a.final_roster])
        image=Image.open(ROOT/'qa-native/world-arena-20261031/account1-match2-pick.jpg').resize((1000,562))
        self.assertEqual(a.identity(np.asarray(image)[105:190,226:311])[0],'16811')
        self.assertEqual(a.identity(np.zeros((85,85,3),np.uint8))[0],None)
    @classmethod
    def setUpClass(cls):
        cls.planner=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json')
        cls.profile=json.loads((ROOT/'qa-native/world-arena-20261031/account3-profile-fixture.json').read_text(encoding='utf-8'))
        cls.rec=Recognizer(ROOT/'profiles/account3.json')
        cls.turn=Image.open(ROOT/'qa-native/world-arena-20261030/turn-cooldown.png').convert('RGB')
        cls.draft=Image.open(ROOT/'qa-native/world-arena-20261030/draft-complete.png').convert('RGB').resize((1000,562))
        cls.panel=SkillPanel(cls.planner.catalog,ROOT/'data-reference/swarfarm/icons/skills',['28613'])
    def adapter(self):
        c=Controller('account3',list(self.profile['favorites']),planner=self.planner)
        c.budget.reserve('contract',30)
        v=WorldVision(ROOT/'profiles',self.rec.energy_bank)
        a=WorldScreenAdapter('account3',c,v,copy.deepcopy(self.profile),ROOT)
        return a,c
    def test_real_cooldown_frame_uses_basic_not_passive_third(self):
        panel=self.panel.describe(self.turn)
        self.assertTrue(panel['verified']);self.assertEqual(panel['actor_com2us_id'],'28613')
        self.assertTrue(panel['ready_skills'][3938]);self.assertFalse(panel['ready_skills'][3948])
        self.assertEqual(panel['selected_skill'],1)
    def test_real_arrows_include_yellow_and_red(self):
        a=ArrowTargets(self.turn,self.profile['arrow_boxes'])
        targets=a.describe(self.turn)
        self.assertEqual({u['affinity'] for u in targets},{'red','yellow'})
        self.assertEqual(a.describe(Image.new('RGB',(1000,562))),[])
    def test_black_screen_does_not_identify_actor(self):
        self.assertFalse(self.panel.describe(Image.new('RGB',(1000,562)))['verified'])
    def test_disabled_skill_panel_is_not_our_actionable_turn(self):
        a,c=self.adapter();a.combat=True
        a.panel=Mock();a.panel.describe.return_value={'verified':True,'actor_com2us_id':'28613',
            'ready_skills':{3938:False,3948:False},'controls':{},'selected_skill':None}
        frame=a.describe(self.turn,time.monotonic())
        self.assertEqual(frame['stage'],'turn_pending');self.assertFalse(frame['verified']);self.assertFalse(frame['own_turn'])
    def test_full_roster_portraits_have_independent_ids(self):
        a,_=self.adapter()
        for identity in a.favorites:
            image=Image.open(ROOT/self.profile['portraits'][identity]).convert('RGB')
            found,gain=a.identity(np.asarray(image))
            self.assertEqual(found,identity);self.assertGreater(gain,.85)
    def test_ban_and_leader_marks_are_distinct(self):
        a,_=self.adapter();im=np.asarray(self.draft)
        for i,box in enumerate(OWN):
            x1,y1,x2,y2=box;portrait=im[y1:y2,x1:x2]
            self.assertEqual(a.red_mark(portrait),i==0)
            self.assertEqual(a.red_mark(portrait,True),i==2)
    def test_own_pick_reads_a_favorite_and_is_fast(self):
        a,c=self.adapter();image=Image.open(ROOT/'qa-native/world-arena-20261030/pick-first.png').convert('RGB')
        now=time.monotonic();f=a.describe(image,now)
        self.assertTrue(f['verified']);self.assertEqual(f['stage'],'pick')
        action=c.plan(f,time.monotonic())
        self.assertEqual((action.kind,action.value),('pick','16615'))
        self.assertLess(a.metrics['maximum_ms'],250)
    def draft_fixture(self,a,banned=False):
        image=self.draft.copy()
        for identity,box in zip(a.favorites,OWN):
            p=Image.open(ROOT/self.profile['portraits'][identity]).convert('RGB')
            image.paste(p.resize((box[2]-box[0],box[3]-box[1])),(box[0],box[1]))
        if banned:
            # Actual captured ban glyph, not a color-only synthetic marker.
            box=OWN[0];w=box[2]-box[0];h=box[3]-box[1]
            mark=(box[0]+int(w*.65),box[1]+int(h*.62),box[0]+int(w*.99),box[1]+int(h*.97))
            image.paste(self.draft.crop(mark),(mark[0],mark[1]))
        return image
    def test_ban_selects_an_observed_opponent_then_confirms(self):
        a,c=self.adapter();a.caption_phase=Mock(return_value=None);a.vision.caption=Mock(return_value='금지할몬스터를선택해주세요')
        a.vision.confirm=Mock(return_value=[614,28])
        image=self.draft_fixture(a);now=time.monotonic();f=a.describe(image,now)
        self.assertTrue(f['verified']);self.assertEqual(len(f['opponent']),5)
        action=c.plan(f,time.monotonic());self.assertEqual(action.kind,'ban')
        self.assertIn(action.value,f['controls']['ban'])
        c.acknowledge(action.token,True)
        confirm=c.plan({**f,'captured_at':time.monotonic(),'selected_ban':action.value},time.monotonic())
        self.assertEqual(confirm.kind,'confirm_ban')
    def test_leader_uses_own_metadata_and_arms_combat_without_slow_start_caption(self):
        a,c=self.adapter();a.caption_phase=Mock(return_value=None);a.vision.caption=Mock(return_value='리더를선택해주세요')
        a.vision.confirm=Mock(return_value=[614,28])
        image=self.draft_fixture(a,True);f=a.describe(image,time.monotonic())
        self.assertTrue(f['verified']);self.assertEqual(len(f['remaining']),4)
        action=c.plan(f,time.monotonic());self.assertEqual(action.kind,'leader')
        self.assertIn(action.value,f['leader_eligible']);self.assertTrue(a.combat)
        c.acknowledge(action.token,True)
        confirm=c.plan({**f,'captured_at':time.monotonic(),'selected_leader':action.value},time.monotonic())
        self.assertEqual(confirm.kind,'confirm_leader')
    def test_other_account_frame_cannot_be_used(self):
        a,c=self.adapter();f=a.describe(Image.new('RGB',(1000,562)),time.monotonic())
        self.assertFalse(f['verified']);self.assertIsNone(c.plan({**f,'account':'account1'},time.monotonic()))
    def test_legal_basic_attack_survives_unknown_actor_hp(self):
        panel=self.panel.describe(self.turn);targets=ArrowTargets(self.turn,self.profile['arrow_boxes']).describe(self.turn)
        c=Controller('account3',self.profile['favorites'],planner=self.planner)
        c.budget.reserve('battle',30)
        f={'verified':True,'account':'account3','captured_at':1.,'stage':'turn','stage_id':'turn1','match_id':'battle',
           'own_turn':True,'actor_id':'28613','actor_com2us_id':'28613','monster_identity_verified':True,
           'combat_state_verified':True,'actor_state':{'id':'28613','hp':None},'ready_skills':panel['ready_skills'],
           'enemies':[{k:v for k,v in u.items() if k in ('id','hp','affinity')} for u in targets],'allies':[]}
        action=c.plan(f,1.)
        self.assertEqual((action.kind,action.value),('skill',1))
        c.acknowledge(action.token,True)
        action=c.plan({**f,'selected_skill':1,'captured_at':1.05},1.05)
        self.assertEqual(action.kind,'target')
        # 2026-11-20 user rule: lowest HP first (was: element 'yellow' first).
        self.assertEqual(action.value,min(targets,key=lambda u:(u['hp'],u['id']))['id'])
    def test_result_waits_for_actual_lobby_wing_decrement(self):
        c=Controller('account3',self.profile['favorites'],planner=self.planner)
        c.budget.reserve('battle',30)
        f={'verified':True,'account':'account3','captured_at':1.,'stage':'result','stage_id':'result','match_id':'battle','result':'victory','wings':None}
        action=c.plan(f,1.);self.assertEqual(action.kind,'close_result');c.acknowledge(action.token,True)
        self.assertEqual(c.budget.data['completed'],0)
        lobby={**f,'stage':'lobby','mode':'ranking','wings':30,'captured_at':1.05}
        self.assertIsNone(c.plan(lobby,1.05));self.assertEqual(c.budget.data['completed'],0)
        self.assertIsNone(c.plan({**lobby,'wings':29,'captured_at':1.1},1.1))
        self.assertEqual(c.budget.data['completed'],1)
    def test_actual_engraving_notice_requires_remember_before_confirm(self):
        a,c=self.adapter();a.profile['allow_incomplete_engraving']=True
        image=Image.open(ROOT/'qa-native/world-arena-20261031/engraving-warning-unchecked.jpg').convert('RGB');f=a.describe(image,time.monotonic())
        self.assertEqual(f['stage'],'engraving_warning');self.assertEqual(f['remember_state'],'unchecked')
        self.assertTrue(f['verified']);self.assertFalse(f['confirm_enabled']);self.assertNotIn('confirm_notice',f['controls'])
        self.assertEqual(c.plan(f,time.monotonic()).kind,'remember_notice')
        a.profile['allow_incomplete_engraving']=False
        f=a.describe(image,time.monotonic());self.assertFalse(f['verified']);self.assertFalse(f['controls'])

    def test_seven_day_label_square_moved_right_20261216(self):
        # 09:35 account2: '7일간 다시 보지 않기' moved the square 10 px right; it read 'unknown' and WA stopped.
        from PIL import ImageDraw
        a,c=self.adapter();a.profile['allow_incomplete_engraving']=True
        image=Image.open(ROOT/'tests/fixtures/wa-engraving-7d-20261216/account2-unchecked.png').convert('RGB')
        f=a.describe(image,time.monotonic())
        self.assertEqual((f['stage'],f['remember_state']),('engraving_warning','unchecked'))
        self.assertTrue(f['verified']);self.assertTrue(400<=f['controls']['remember_notice'][0]*1000/image.size[0]<=406)
        self.assertEqual(c.plan(f,time.monotonic()).kind,'remember_notice')
        checked=image.resize((1000,562));d=ImageDraw.Draw(checked)
        d.line([(397,329),(402,335),(410,322)],fill=(240,200,40),width=3)
        f=a.describe(checked.resize(image.size),time.monotonic())
        self.assertEqual(f['remember_state'],'checked');self.assertTrue(f['confirm_enabled'])
        first=Image.open(ROOT/'qa-native/world-arena-20261031/engraving-warning-unchecked.jpg').convert('RGB')
        old=a.describe(first,time.monotonic())
        self.assertAlmostEqual(old['controls']['remember_notice'][0]*1000/first.size[0],394,delta=1.5)




    def test_real_selected_pick_confirms_even_when_pool_disabled(self):
        a,c=self.adapter()
        im=Image.open(ROOT/'qa-native/world-arena-20261031/draft-live.jpg').convert('RGB')
        a.vision.caption=Mock(return_value='몬스터를선택해주세요')
        f=a.describe(im,time.monotonic())
        self.assertTrue(f['verified']);self.assertTrue(f['confirm_enabled'])
        self.assertEqual(f['tentative'],['28915'])
        self.assertEqual(c.plan(f,time.monotonic()).kind,'confirm_pick')
    def test_live_lobby_ignores_emulator_key_hint_and_reads_wings(self):
        a,c=self.adapter();c.budget.data['pending']=None
        for file,expected in [('lobby-current.jpg',30),('lobby-29.jpg',29)]:
            f=a.describe(Image.open(ROOT/'qa-native/world-arena-20261031'/file).convert('RGB'),time.monotonic())
            self.assertTrue(f['verified']);self.assertEqual(f['wings'],expected)
    def test_opponent_quit_is_positive_victory_result(self):
        a,c=self.adapter()
        f=a.describe(Image.open(ROOT/'qa-native/world-arena-20261031/draft-live2.jpg').convert('RGB'),time.monotonic())
        self.assertEqual(f['stage'],'result');self.assertEqual(f['result'],'victory')

    def test_recorded_draft_phases_are_classified_without_ocr(self):
        a,c=self.adapter()
        root=ROOT/'evidence/legacy-replay/7d2d05be211d4fa19fb08ac5eb86cf04'
        for number,expected in [(7,'pick'),(10,'opponent_pick'),(21,'ban'),(28,'leader'),(57,'starting')]:
            im=Image.open(root/f'{number:04d}.jpg').convert('RGB')
            self.assertEqual(a.caption_phase(normalized(im)),expected)
        ban=a.describe(Image.open(root/'0021.jpg').convert('RGB'),time.monotonic())
        self.assertTrue(ban['verified']);self.assertEqual(len(ban['opponent']),5)
        leader=a.describe(Image.open(root/'0028.jpg').convert('RGB'),time.monotonic())
        self.assertTrue(leader['verified']);self.assertEqual(len(leader['remaining']),4)
        self.assertIsNotNone(c.plan(leader,time.monotonic()))
    def test_recorded_green_target_and_late_turn_use_active_skill(self):
        a,c=self.adapter();a.combat=True
        im=Image.open(ROOT/'qa-native/world-arena-20261031/match2-next.jpg').convert('RGB')
        f=a.describe(im,time.monotonic())
        self.assertEqual(f['stage'],'turn');self.assertTrue(f['ready_skills'][1090])
        action=c.plan(f,time.monotonic());self.assertEqual((action.kind,action.value),('skill',2))
        self.assertEqual(f['enemies'][0]['affinity'],'green')

    def test_live_yellow_arrows_produce_basic_attack_and_target(self):
        a,c=self.adapter();a.combat=True
        im=Image.open(ROOT/'qa-native/world-arena-20261031/match5-turn.jpg').convert('RGB')
        f=a.describe(im,time.monotonic());action=c.plan(f,time.monotonic())
        # 2026-11-20 21:40: skill 1 is already highlighted -> aim at once (no re-select tap).
        if f.get('selected_skill')==1:
            self.assertEqual(action.kind,'target');self.assertIn(action.value,f['controls']['target']);return
        self.assertEqual((action.kind,action.value),('skill',1))
        c.acknowledge(action.token,True)
        f=a.describe(im,time.monotonic());target=c.plan(f,time.monotonic())
        self.assertEqual(target.kind,'target');self.assertIn(target.value,f['controls']['target'])
    def test_live_banned_center_slot_is_excluded_from_leader(self):
        a,c=self.adapter()
        root=ROOT/'evidence/legacy-replay/3ce87bed087f4a6bb81d75f9988c3c5d'
        files=[p for p in root.glob('*.json') if json.loads(p.read_text())['stage']=='ban']
        a.describe(Image.open(sorted(files)[0].with_suffix('.jpg')).convert('RGB'),time.monotonic())
        f=a.describe(Image.open(ROOT/'qa-native/world-arena-20261031/match5-ban.jpg').convert('RGB'),time.monotonic())
        self.assertTrue(f['verified']);self.assertEqual(len(f['remaining']),4)
        self.assertNotIn('11615',f['remaining']);self.assertEqual(c.plan(f,time.monotonic()).kind,'leader')

    def test_full_hp_capture_is_not_treated_as_eighty_percent_hp(self):
        a,c=self.adapter()
        units=a.health(Image.open(ROOT/'qa-native/world-arena-20261031/match2-next.jpg').convert('RGB'))
        self.assertEqual(len(units),4)
        self.assertTrue(all(.9<=u['hp']<=1 for u in units))
