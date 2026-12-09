"""Celia S2 selected glow remains ready; cooldown/passive guards remain strict."""
import copy
import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from PIL import Image
from swmanager.skill_catalog import SkillPlanner,UnitState
from swmanager.world_arena import Controller,catalog_decision
from swmanager.world_arena_runtime import GuardedDispatcher,LocalRunner
from swmanager.world_arena_screen import SkillPanel

ROOT=Path(__file__).resolve().parents[1]
EVIDENCE=ROOT/'data-runtime/world-arena-evidence'
GLOW='7d6f0268878744de8608c5bd3134e9d7'
EARLIER='149f69054b65404c8556639747ed16a9'


class LightHarpPlanner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.planner=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json')

    def choose(self,ready,targets=None,**kwargs):
        actor=UnitState('actor',float('nan'));enemy=UnitState('enemy',.7)
        return self.planner.choose('21414',actor,[actor],[enemy],ready,targets,**kwargs)

    def test_shared_policy_for_all_accounts_prefers_ready_s2_and_never_passive_s3(self):
        for account in ('account1','account2','account3'):
            self.planner.target_account=account
            d=self.choose({1642:True,1647:True,1652:True})
            self.assertEqual((d.slot,d.skill_id),(2,1647),account)

    def test_cooldown_missing_or_unverified_s2_readiness_does_not_authorize_it(self):
        for ready in ({1642:True,1647:False},{1642:True},{1642:True,1647:None}):
            self.assertEqual(self.choose(ready).slot,1)

    def test_explicit_empty_target_mask_and_silence_or_provoke_remain_authoritative(self):
        ready={1642:True,1647:True}
        self.assertEqual(self.choose(ready,{1642:{'enemy'},1647:set()}).slot,1)
        self.assertIsNone(self.choose(ready,{1642:set(),1647:set()}))
        self.assertEqual(self.choose(ready,silenced=True).slot,1)
        self.assertEqual(self.choose(ready,provoked=True).slot,1)

    def test_wrong_phase_combat_verification_never_authorizes_any_skill(self):
        frame={'monster_identity_verified':True,'combat_state_verified':False,
               'actor_com2us_id':'21414','actor_state':{'id':'actor','hp':None},
               'ready_skills':{1642:True,1647:True},'enemies':[{'id':'enemy','hp':.7}]}
        self.assertIsNone(catalog_decision(self.planner,frame))

    def test_existing_critical_care_and_legal_targets_are_unchanged(self):
        p=self.planner;actor=UnitState('actor',1);hurt=UnitState('hurt',.12,debuffs={'Stun'})
        enemy=UnitState('enemy',.8)
        ready={sid:True for sid in p.monsters['19114']['active_skill_ids']}
        d=p.choose('19114',actor,[actor,hurt],[enemy],ready)
        self.assertIn(d.slot,(2,3));self.assertIn('회복',d.reason)


class LightHarpSavedGlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (EVIDENCE/GLOW/'0059.jpg').exists():raise unittest.SkipTest('saved Celia evidence required')
        cls.planner=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json')
        cls.profile=json.loads((ROOT/'profiles/world-arena-account3.json').read_text(encoding='utf-8'))

    def panel(self):
        return SkillPanel(self.planner.catalog,ROOT/'data-reference/swarfarm/icons/skills',self.profile['favorites'])

    def describe(self,panel,mid,name):
        with Image.open(EVIDENCE/mid/name) as image:return panel.describe(image)

    def test_selected_s2_gold_flare_is_ready_and_still_selected_two(self):
        p=self.panel()
        for name in ('0059.jpg','0060.jpg','0083.jpg'):
            f=self.describe(p,GLOW,name)
            self.assertTrue(f['verified'],name);self.assertEqual(f['actor_com2us_id'],'21414')
            self.assertTrue(f['ready_skills'].get(1647),name)
            self.assertEqual(f['selected_skill'],2,name)
            self.assertFalse(f['ready_skills'].get(1652),name)

    def test_real_s2_cooldown_two_and_one_remain_unavailable(self):
        p=self.panel()
        for name in ('0059.jpg','0071.jpg','0114.jpg','0118.jpg'):
            f=self.describe(p,EARLIER,name)
            self.assertIsNot(f.get('ready_skills',{}).get(1647),True,name)
            self.assertFalse(f.get('ready_skills',{}).get(1652),name)

    def test_exact_icon_cache_does_not_carry_readiness_through_cooldowns(self):
        p=self.panel()
        for mid,name,ready in ((GLOW,'0059.jpg',True),(EARLIER,'0059.jpg',False),
                               (EARLIER,'0071.jpg',False),(GLOW,'0059.jpg',True)):
            f=self.describe(p,mid,name)
            self.assertEqual(f.get('ready_skills',{}).get(1647) is True,ready,(mid,name))

    def test_real_preselection_to_glow_replay_targets_s2_instead_of_falling_back_to_basic(self):
        panel=self.panel();frames=[]
        for index,name in enumerate(('0058','0059')):
            f=copy.deepcopy(json.loads((EVIDENCE/GLOW/(name+'.json')).read_text(encoding='utf-8'))['frame'])
            visual=self.describe(panel,GLOW,name+'.jpg')
            f.update(captured_at=1+index*.1,ready_skills=visual['ready_skills'],selected_skill=visual['selected_skill'])
            if index:f['valid_skill_targets']={1647:[u['id'] for u in f['enemies']]}
            frames.append(f)
        c=Controller('account3',self.profile['favorites'],planner=self.planner)
        c.budget.reserve(GLOW,30)
        clock=[1.];fresh=[frames[0]];tap=Mock(return_value=True)
        r=LocalRunner(c,GuardedDispatcher(lambda:fresh[0],tap,lambda:clock[0],lambda:False),Mock())
        first=r.step(frames[0],clock[0]);self.assertEqual((first.kind,first.value),('skill',2))
        clock[0]=1.1;fresh[0]=frames[1]
        following=r.step(frames[1],clock[0])
        self.assertIsNotNone(following)
        self.assertEqual(following.kind,'target')
        self.assertEqual(c.data['selection']['skill_id'],1647)


if __name__=='__main__':unittest.main()
