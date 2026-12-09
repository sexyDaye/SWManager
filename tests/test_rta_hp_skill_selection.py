import copy,json,os,unittest
from pathlib import Path
from unittest.mock import Mock
from PIL import Image
import cv2

from swmanager.world_arena import Controller,Action,catalog_decision
from swmanager.world_arena_runtime import LocalRunner,GuardedDispatcher
from swmanager.skill_catalog import SkillPlanner
from swmanager.world_arena_live import WorldVision
from swmanager.vision import Recognizer
from rta_local.runner import PolicyAdapter

ROOT=Path(os.environ.get('RTA_TEST_PROJECT_ROOT',Path(__file__).resolve().parents[1]))
FIXTURES=Path(os.environ.get('RTA_HP_SELECTION_FIXTURES',ROOT/'evidence/rta-hp-skill-selection-20261106'))
cv2.setNumThreads(1)


class HpSkillSelectionReplayTests(unittest.TestCase):
    CASES=(('xing-zhe-ready-s2',16813,1132),('tian-lang-ready-s2',21214,2134),('layla-ready-s2',28613,3943))

    @classmethod
    def setUpClass(cls):
        cls.profile=json.loads((ROOT/'profiles/rta-local-account1.json').read_text(encoding='utf8'))
        cls.planner=SkillPlanner.load(ROOT/cls.profile['catalog'])
        cls.planner.target_policy='debuff_hp';cls.planner.target_account='account1'
        cls.rec=Recognizer(ROOT/'profiles/account1.json')

    def adapter(self):
        c=Controller('account1',self.profile['favorites'],planner=self.planner);c.budget.reserve('hp-selection',30)
        a=PolicyAdapter('account1',c,WorldVision(ROOT/'profiles',self.rec.energy_bank),copy.deepcopy(self.profile),ROOT)
        a.combat=True
        return a,c

    def test_three_actual_ready_s2_photos_can_select_higher_instead_of_forced_basic(self):
        for name,identity,sid in self.CASES:
            with self.subTest(photo=name):
                a,c=self.adapter();f=a.describe(Image.open(FIXTURES/(name+'.jpg')),1.)
                self.assertEqual((f['verified'],f['stage'],f['actor_com2us_id']),(True,'turn',str(identity)))
                # Improved geometry may now verify arrows on these same
                # pixels. Both paths must preserve the ready S2 choice.
                self.assertIn(f['target_fallback'],(None,'visible_enemy_hp'))
                self.assertTrue(f['ready_skills'][sid]);self.assertFalse(f['force_basic_attack'])
                self.assertIsNone(f['valid_skill_targets'])
                action=c.plan(f,1.)
                self.assertEqual((action.kind,action.value),('skill',2))
                # The old flag alone reproduces the rejected S1-only policy.
                old=catalog_decision(self.planner,{**f,'force_basic_attack':True})
                self.assertEqual(old.slot,1)

    def test_verified_selected_higher_enemy_skill_uses_live_hp_target_mask(self):
        for name,_,sid in self.CASES:
            with self.subTest(photo=name):
                a,c=self.adapter();image=Image.open(FIXTURES/(name+'.jpg'))
                # Exercise actual HP context independently of whether a newer
                # arrow recognizer succeeds on this archived picture.
                a.targets.describe=Mock(return_value=[])
                f=a.describe(image,1.);c.plan(f,1.)
                panel=a.panel.describe(image);panel['selected_skill']=2
                a.panel.describe=Mock(return_value=panel)
                selected=a.describe(image,1.1)
                self.assertEqual(selected['target_fallback'],'visible_enemy_hp')
                self.assertEqual(selected['valid_skill_targets'],{sid:[u['id'] for u in selected['enemies']]})
                self.assertFalse(selected['force_basic_attack'])
                self.assertIsNotNone(catalog_decision(self.planner,selected,sid))

    def test_guard_never_authorizes_nonbasic_attack_from_hp_body_points(self):
        a,_=self.adapter();a.targets.describe=Mock(return_value=[])
        f=a.describe(Image.open(FIXTURES/'xing-zhe-ready-s2.jpg'),1.)
        self.assertEqual(f['target_fallback'],'visible_enemy_hp')
        raw=next(iter(f['controls']['target']));tap=Mock(return_value=True)
        for slot in (2,3):
            selected={**f,'selected_skill':slot}
            guard=GuardedDispatcher(lambda:selected,tap,lambda:1.,lambda:False)
            self.assertFalse(guard(Action('target',raw,'target'),selected))
        tap.assert_not_called()
        guard=GuardedDispatcher(lambda:f,tap,lambda:1.,lambda:False)
        self.assertTrue(guard(Action('target',raw,'basic'),f))
        tap.assert_called_once()

    def test_higher_selected_and_fresh_arrows_allow_immediate_target(self):
        a,c=self.adapter();f=a.describe(Image.open(FIXTURES/'xing-zhe-ready-s2.jpg'),1.)
        clock=[1.];fresh=[f];tap=Mock(return_value=True);reports=[]
        d=GuardedDispatcher(lambda:fresh[0],tap,lambda:clock[0],lambda:False)
        r=LocalRunner(c,d,reports.append)
        self.assertEqual(r.step(f,1.).value,2)
        raw=f['enemies'][0]['id'];sid=c.data['selection']['skill_id']
        selected={**f,'captured_at':1.1,'selected_skill':2,'valid_skill_targets':{sid:[]}}
        clock[0]=1.1;fresh[0]=selected
        self.assertIsNone(r.step(selected,1.1));self.assertEqual(tap.call_count,1)
        enemy={**f['enemies'][0],'id':'enemy:0'}
        arrows={**selected,'captured_at':1.2,'target_fallback':None,'enemies':[enemy],
                'valid_skill_targets':{sid:['enemy:0']},'controls':{'target':{'enemy:0':[300,160]}}}
        clock[0]=1.2;fresh[0]=arrows
        attack=r.step(arrows,1.2)
        self.assertEqual((attack.kind,attack.value),('target','enemy:0'))
        self.assertEqual(tap.call_args.args,((300,160),));self.assertFalse(reports)

    def test_missing_arrows_keep_existing_grace_then_permit_basic_fallback(self):
        a,c=self.adapter();a.targets.describe=Mock(return_value=[])
        f=a.describe(Image.open(FIXTURES/'xing-zhe-ready-s2.jpg'),1.)
        self.assertEqual(f['target_fallback'],'visible_enemy_hp')
        clock=[1.];fresh=[f];tap=Mock(return_value=True);reports=[]
        r=LocalRunner(c,GuardedDispatcher(lambda:fresh[0],tap,lambda:clock[0],lambda:False),reports.append)
        self.assertEqual(r.step(f,1.).value,2)
        sid=c.data['selection']['skill_id']
        for now in (1.1,1.8):
            selected={**f,'captured_at':now,'selected_skill':2,'valid_skill_targets':{sid:[]}}
            clock[0]=now;fresh[0]=selected
            self.assertIsNone(r.step(selected,now))
        self.assertEqual(tap.call_count,1)
        selected={**selected,'captured_at':2.4};clock[0]=2.4;fresh[0]=selected
        basic=r.step(selected,2.4)
        self.assertEqual((basic.kind,basic.value),('skill',1));self.assertEqual(tap.call_count,2)
        self.assertFalse(reports)

    def test_cooldown_or_passive_readiness_cannot_enable_higher_selection(self):
        a,_=self.adapter();f=a.describe(Image.open(FIXTURES/'xing-zhe-ready-s2.jpg'),1.)
        ready={sid:(enabled if self.planner.skills[str(sid)]['slot']==1 else False) for sid,enabled in f['ready_skills'].items()}
        self.assertEqual(catalog_decision(self.planner,{**f,'ready_skills':ready}).slot,1)
        passive=next(s for s in self.planner.monsters['16813']['skill_ids'] if self.planner.skills[str(s)]['passive'])
        self.assertIsNone(catalog_decision(self.planner,{**f,'ready_skills':{passive:True}}))

    def test_first_care_selection_is_not_forced_basic_and_never_infers_self_hp(self):
        a,_=self.adapter();f=a.describe(Image.open(FIXTURES/'xing-zhe-ready-s2.jpg'),1.)
        allies=[{'id':'ally','hp':.2}]
        fran={**f,'actor_com2us_id':19114,'actor_state':{'id':'actor','hp':1},'allies':allies,
              'ready_skills':{392:True},'valid_skill_targets':None}
        self.assertEqual(catalog_decision(self.planner,fran).slot,3)
        lukan={**fran,'actor_com2us_id':11113,'ready_skills':{188:True},'actor_state':{'id':'actor','hp':None}}
        self.assertIsNone(catalog_decision(self.planner,lukan))
        lukan['actor_state']['hp']=.2
        self.assertEqual(catalog_decision(self.planner,lukan).slot,3)


if __name__=='__main__':unittest.main()
