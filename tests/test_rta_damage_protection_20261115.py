"""Verified damage-protection buffs cannot waste a plain damaging cooldown."""
import copy
import json
import math
from pathlib import Path
import unittest

from PIL import Image
from rta_local.policy import LocalController,kill_order,focus_target_order
from rta_local.status_effects import DebuffReader,StatusIcons
from swmanager.skill_catalog import SkillPlanner,UnitState
from swmanager.world_arena import catalog_decision
from swmanager.world_arena_screen import ArrowTargets,normalized

ROOT=Path(__file__).resolve().parents[1]
MATCH='7d6f0268878744de8608c5bd3134e9d7'
FRAME=ROOT/'data-runtime/world-arena-evidence'/MATCH/'0034.jpg'


def enemy(key,hp,buffs=(),**kw):
    return UnitState(key,hp,buffs=set(buffs),**kw)


class DamageProtection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json')

    def choose(self,enemies,ready=None,mask=None,monster='30415'):
        return self.planner.choose(monster,UnitState('actor',math.nan),[],enemies,
            ready or {4384:True,4389:True,4394:True},mask,
            target_context={'target_uid':enemies[0].uid,'traits':{}})

    def test_all_known_invincible_prefers_legal_basic_to_black_flash(self):
        d=self.choose([enemy('e0',.05,{'invincible'}),enemy('e1',.8,{'invincibility'})])
        self.assertIsNotNone(d)
        self.assertEqual((d.slot,d.skill_id),(1,4384))

    def test_live_white_shield_is_defend_not_invincibility(self):
        if not FRAME.exists():self.skipTest('live frame required')
        spec=json.loads((ROOT/'profiles/world-arena-account3.json').read_text(encoding='utf-8'))
        with Image.open(FRAME) as raw,Image.open(ROOT/spec['arrow_reference']) as reference:
            targets=ArrowTargets(reference,spec['arrow_boxes']).describe(normalized(raw),target_side='enemy')
            out={u['id']:u for u in DebuffReader().read(normalized(raw),targets,raw=raw)}
        self.assertIn('defend',out['enemy:0']['buffs'])
        self.assertNotIn('invincible',out['enemy:0']['buffs'])
        self.assertIn('invincible',out['enemy:3']['buffs'])
        self.assertNotIn('defend',out['enemy:3']['buffs'])
        for key in ('enemy:1','enemy:2'):
            self.assertNotIn('defend',out[key]['buffs'])
            self.assertNotIn('invincible',out[key]['buffs'])

    def test_defend_is_lower_priority_and_releases_sticky_focus(self):
        protected=enemy('e0',.01,{'defend'},uid='old')
        clear=enemy('e1',.9,uid='clear')
        self.assertEqual(kill_order([protected,clear])[0].id,'e1')
        self.assertEqual(focus_target_order([protected,clear],{'target_uid':'old'})[0].id,'e1')
        self.assertEqual(self.choose([protected,clear]).target_id,'e1')

    def test_all_defended_prefers_legal_basic(self):
        d=self.choose([enemy('e0',.5,{'defend'}),enemy('e1',.8,{'defend'})])
        self.assertEqual(d.slot,1)

    def test_species_or_ordinary_shield_is_not_invincibility(self):
        monkey=enemy('e0',.05,{'shield'},com2us_id='16811',identity_verified=True)
        d=self.choose([monkey,enemy('e1',.9)])
        self.assertEqual((d.slot,d.target_id),(3,'e0'))

    def test_valid_target_mask_and_provoke_remain_authoritative(self):
        protected=enemy('protected',.1,{'invincible'})
        clear=enemy('clear',.8)
        mask={4384:{'protected'},4389:{'protected'},4394:{'protected'}}
        d=self.choose([protected,clear],mask=mask)
        self.assertEqual((d.slot,d.target_id),(1,'protected'))
        self.assertIsNone(self.choose([protected,clear],mask={4384:set(),4389:set(),4394:set()}))

    def test_real_strip_is_allowed_on_protected_enemy(self):
        # Shi Hou's Alter Ego Attack actually strips each hit; species alone
        # does not determine whether a selected attack can remove a buff.
        d=self.choose([enemy('protected',.4,{'invincible'})],ready={1127:True,1134:True,1137:True},monster='16811')
        self.assertEqual(d.slot,3)

    def test_self_care_is_not_blocked_by_enemy_protection(self):
        # Pontos' user-priority team protection remains usable.
        profile=self.planner.monsters['19714']
        ready={sid:True for sid in profile['active_skill_ids']}
        d=self.choose([enemy('protected',.4,{'invincible'})],ready=ready,monster='19714')
        self.assertEqual(d.slot,3)

    def frame(self,account,buffs='invincible'):
        return {'account':account,'match_id':'protected-'+account,'verified':True,'stage':'turn','stage_id':'turn:1','captured_at':1.,
                'own_turn':True,'actor_id':'30415','actor_com2us_id':'30415','monster_identity_verified':True,
                'combat_state_verified':True,'actor_state':{'id':'30415','hp':None},'allies':[],
                'enemies':[{'id':'e0','hp':.5,'buffs':[buffs],'uid':'old'}],
                'ready_skills':{'4384':True,'4389':True,'4394':True},'selected_skill':3,
                'valid_skill_targets':{'4394':['e0']},'controls':{'skill':{'1':[10,10],'2':[20,10],'3':[30,10]},'target':{'e0':[20,20]}}}

    def test_each_account_reselects_basic_if_protection_arrives_after_skill_selection(self):
        for account in ('account1','account2','account3'):
            for buff in ('invincible','defend'):
                with self.subTest(account=account,buff=buff):
                    frame=self.frame(account,buff)
                    c=LocalController(account,['30415']+[str(i) for i in range(9)],planner=self.planner);c.budget.reserve(frame['match_id'],30)
                    token=frame['match_id']+':'+frame['stage_id']
                    c.data['selection']={'token':token,'slot':3,'skill_id':4394,'reason':'previous selection'}
                    c.data['acked']=[token+':skill']
                    action=c.plan(frame,1.)
                    self.assertIsNotNone(action)
                    self.assertEqual((action.kind,action.value),('skill',1))
                    self.assertEqual(c.data['selection']['slot'],1)
                    self.assertTrue(c.acknowledge(action.token,True))
                    fresh={**frame,'selected_skill':1,'valid_skill_targets':{'4384':['e0']}}
                    target=c.plan(fresh,1.)
                    self.assertEqual((target.kind,target.value),('target','e0'))

    def test_protected_selection_does_not_drop_uncertain_target_input(self):
        frame=self.frame('account1')
        c=LocalController('account1',['30415']+[str(i) for i in range(9)],planner=self.planner);c.budget.reserve(frame['match_id'],30)
        token=frame['match_id']+':'+frame['stage_id']
        c.data['selection']={'token':token,'slot':3,'skill_id':4394}
        pending={'kind':'target','value':'e0','token':token+':target'};c.data['pending_action']=pending
        c.plan(frame,1.)
        self.assertEqual(c.data['pending_action'],pending)

    def test_stale_or_paused_facts_do_not_rewrite_selection(self):
        for change in ({'captured_at':0.},{'paused':True},{'emergency':True},
                       {'unresolved_transaction':True},{'actor_id':'different'}):
            with self.subTest(change=change):
                frame={**self.frame('account1'),**change}
                c=LocalController('account1',['30415']+[str(i) for i in range(9)],planner=self.planner)
                c.budget.reserve(frame['match_id'],30)
                selected={'token':frame['match_id']+':'+frame['stage_id'],'slot':3,'skill_id':4394}
                c.data['selection']=copy.deepcopy(selected)
                c.plan(frame,1.)
                self.assertEqual(c.data['selection'],selected)

    def test_live_defended_target_is_replaced_by_unprotected_target(self):
        if not FRAME.exists():self.skipTest('live frame required')
        spec=json.loads((ROOT/'profiles/world-arena-account3.json').read_text(encoding='utf-8'))
        with Image.open(FRAME) as raw,Image.open(ROOT/spec['arrow_reference']) as reference:
            targets=ArrowTargets(reference,spec['arrow_boxes']).describe(normalized(raw),target_side='enemy')
            targets=DebuffReader().read(normalized(raw),targets,raw=raw)
        units=[UnitState(u['id'],u['hp'],buffs=set(u.get('buffs',())),debuffs=set(u.get('debuffs',()))) for u in targets]
        d=self.choose(units)
        self.assertEqual(d.slot,3)
        self.assertIn(d.target_id,('enemy:1','enemy:2'))

    def test_actual_frame_uses_nonprotected_target_for_every_account(self):
        if not FRAME.exists():self.skipTest('live frame required')
        spec=json.loads((ROOT/'profiles/world-arena-account3.json').read_text(encoding='utf-8'))
        with Image.open(FRAME) as raw,Image.open(ROOT/spec['arrow_reference']) as reference:
            targets=ArrowTargets(reference,spec['arrow_boxes']).describe(normalized(raw),target_side='enemy')
            targets=DebuffReader().read(normalized(raw),targets,raw=raw)
        frame=json.loads(FRAME.with_suffix('.json').read_text(encoding='utf-8'))['frame']
        frame['enemies']=[{'id':u['id'],'hp':u['hp'],'buffs':u.get('buffs',[]),'debuffs':u.get('debuffs',[]),
                           'uid':u['id']} for u in targets]
        for account in ('account1','account2','account3'):
            with self.subTest(account=account):
                current={**frame,'account':account}
                c=LocalController(account,['30415']+[str(i) for i in range(9)],planner=self.planner)
                c.budget.reserve(current['match_id'],30)
                token=current['match_id']+':'+current['stage_id']
                c.data['selection']={'token':token,'slot':3,'skill_id':4394}
                c.data['focus_fire']={'account':account,'match_id':current['match_id'],'target_uid':'enemy:0'}
                action=c.plan(current,current['captured_at']+.01)
                self.assertEqual(action.kind,'target')
                self.assertIn(action.value,('enemy:1','enemy:2'))
                self.assertEqual(c.data['selection']['slot'],3)

    def test_celia_nondamaging_control_is_not_treated_as_blocked_damage(self):
        d=self.choose([enemy('protected',.4,{'defend'})],ready={1647:True},monster='21414')
        self.assertIsNotNone(d)
        self.assertEqual(d.slot,2)


if __name__=='__main__':unittest.main()
