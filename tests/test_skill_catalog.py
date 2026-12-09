import json,time,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from swmanager.skill_catalog import SkillPlanner,UnitState,compile_skill,compile_catalog
ROOT=Path(__file__).resolve().parents[1]
class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json')
    def ready(self,mid):return {sid:True for sid in self.p.monsters[str(mid)]['active_skill_ids']}
    def test_complete_monster_skill_references(self):
        for m in self.p.monsters.values():
            for sid in m['skill_ids']:self.assertIn(str(sid),self.p.skills)
    def test_cache_counts(self):
        self.assertEqual(len(self.p.monsters),3141);self.assertEqual(len(self.p.skills),5418)
    def test_passive_never_selected(self):
        a=UnitState('a',1);e=UnitState('e',1,affinity='green')
        d=self.p.choose(14712,a,[a],[e],self.ready(14712));self.assertIn(d.slot,(1,2))
    def test_active_three_precedes_basic_control_score(self):
        a=UnitState('a',1);e=UnitState('e',1,affinity='green')
        self.assertEqual(self.p.choose(11811,a,[a],[e],self.ready(11811)).slot,3)
    def test_passive_three_immediately_uses_two(self):
        a=UnitState('a',1);e=UnitState('e',1,affinity='green')
        self.assertEqual(self.p.choose(16615,a,[a],[e],self.ready(16615)).slot,2)
    def test_three_on_cooldown_immediately_uses_two(self):
        a=UnitState('a',1);e=UnitState('e',1,affinity='green');ready=self.ready(11811)
        ready[961]=False
        self.assertEqual(self.p.choose(11811,a,[a],[e],ready).slot,2)
    def test_woosa_team_shield_immunity(self):
        a=UnitState('a',1);b=UnitState('b',1);e=UnitState('e',1,affinity='green')
        d=self.p.choose(18611,a,[a,b],[e],self.ready(18611));self.assertEqual(d.slot,3);self.assertIsNone(d.target_id)
    def test_do_not_recast_existing_shield_immunity(self):
        a=UnitState('a',1,buffs={'Shield','Immunity'},immunity=True);e=UnitState('e',1,affinity='green')
        self.assertNotEqual(self.p.choose(18611,a,[a],[e],self.ready(18611)).slot,3)
    def test_fran_emergency_care(self):
        a=UnitState('a',1);b=UnitState('b',.12,debuffs={'Stun'});e=UnitState('e',1,affinity='green')
        d=self.p.choose(19114,a,[a,b],[e],self.ready(19114));self.assertIn(d.slot,(2,3));self.assertIn('회복',d.reason)
    def test_heal_blocked_no_heal_only(self):
        s={'id':1,'name':'Heal','slot':2,'passive':False,'hits':0,'effects':[{'effect':{'id':35,'name':'Heal','type':'Neutral'},'single_target':True}]}
        cs=compile_skill(s);p=SkillPlanner({'monsters':{'1':{'active_skill_ids':[1]}},'skills':{'1':cs}})
        a=UnitState('a',.1,heal_blocked=True);self.assertIsNone(p.choose(1,a,[a],[],{1:True}))
    def test_lulu_missing_structured_effects_are_overridden(self):
        s=self.p.skills['3004'];self.assertEqual(s['target'],'ally');self.assertIn('cleanse',s['roles']);self.assertIn('override_note',s)
    def test_lulu_cleanse_then_care(self):
        a=UnitState('a',1);b=UnitState('b',.15,debuffs={'Unrecoverable'},heal_blocked=True);e=UnitState('e',1,affinity='green')
        d=self.p.choose(13231,a,[a,b],[e],self.ready(13231));self.assertIn(d.slot,(2,3));self.assertIn('해제',d.reason)
    def test_chasun_balance_is_not_normal_heal(self):
        a=UnitState('a',.1,heal_blocked=True);b=UnitState('b',1,heal_blocked=True);e=UnitState('e',1,affinity='green')
        d=self.p.choose(18313,a,[a,b],[e],self.ready(18313));self.assertEqual(d.slot,3);self.assertEqual(d.target_id,'b')
    def test_jamire_reset_only_when_cooldowns_known(self):
        a=UnitState('a',1);b=UnitState('b',1,cooldowns={11:3,12:3});e=UnitState('e',1,affinity='green')
        d=self.p.choose(14413,a,[a,b],[e],self.ready(14413));self.assertEqual(d.slot,3)
        b.cooldowns={};self.assertNotEqual(self.p.choose(14413,a,[a,b],[e],self.ready(14413)).slot,3)
    def test_provoke_forces_selectable_target_and_basic(self):
        a=UnitState('a',1);g=UnitState('g',.1,affinity='green',selectable=False);r=UnitState('r',1,affinity='red')
        ready=self.ready(14712);mask={sid:{'r'} for sid in ready}
        d=self.p.choose(14712,a,[a],[g,r],ready,mask,provoked=True);self.assertEqual((d.slot,d.target_id),(1,'r'))
    def test_silence_basic_only(self):
        a=UnitState('a',1);e=UnitState('e',1,affinity='green')
        self.assertEqual(self.p.choose(18611,a,[a],[e],self.ready(18611),silenced=True).slot,1)
    def test_attack_affinity_priority(self):
        # 2026-11-20 user rule (all modes): a 1% enemy is killed before a full-HP
        # element-advantage target (was 'g').
        a=UnitState('a',1);g=UnitState('g',1,affinity='green');r=UnitState('r',.01,affinity='red')
        self.assertEqual(self.p.choose(14712,a,[a],[r,g],self.ready(14712)).target_id,'r')
    def test_explicit_empty_target_mask_forbids_attack(self):
        a=UnitState('a',1);e=UnitState('e',1,affinity='green');ready=self.ready(14712)
        self.assertIsNone(self.p.choose(14712,a,[a],[e],ready,{sid:set() for sid in ready}))
    def test_aoe_care_does_not_require_clickable_target(self):
        a=UnitState('a',1,selectable=False);d=self.p.choose(18611,a,[a],[],{1197:True},{1197:set()})
        self.assertEqual(d.slot,3);self.assertIsNone(d.target_id)
    def test_unknown_monster_no_guess(self):
        a=UnitState('a',1);self.assertIsNone(self.p.choose(-1,a,[a],[],{}))
    def test_unknown_ready_never_authorizes_skill(self):
        a=UnitState('a',1);self.assertIsNone(self.p.choose(19114,a,[a],[],{}))
    def test_shizuka_history_skill_not_blindly_cast(self):
        a=UnitState('a',1);self.assertIsNone(self.p.choose(25011,a,[a],[],{3080:True}))
    def test_no_network_during_decision(self):
        a=UnitState('a',1);e=UnitState('e',1,affinity='green')
        with patch('urllib.request.urlopen',side_effect=AssertionError('network in combat')):
            self.assertIsNotNone(self.p.choose(14712,a,[a],[e],self.ready(14712)))
    def test_tampered_snapshot_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'manifest.json').write_text(json.dumps({'complete':True,'endpoints':{'skills':{'sha256':'wrong'}}}));(p/'skills.json').write_text('[]')
            with self.assertRaisesRegex(ValueError,'integrity'):compile_catalog(p)

    def test_tampered_compiled_catalog_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'catalog.json').write_text('{}')
            (p/'catalog.manifest.json').write_text(json.dumps({'catalog_sha256':'wrong'}))
            with self.assertRaisesRegex(ValueError,'compiled_catalog_integrity_failure'):
                SkillPlanner.load(p/'catalog.json')

    def test_care_formulas_do_not_mean_enemy_damage(self):
        for sid in ('392','4195'):
            skill=self.p.skills[sid]
            self.assertEqual(skill['target'],'allies');self.assertFalse(skill['damage'])
    def test_attack_with_team_heal_still_targets_enemy(self):
        self.assertEqual(self.p.skills['1194']['target'],'enemy')
        self.assertTrue(self.p.skills['1194']['damage'])
    def test_attack_descriptions_with_self_buff_or_hp_scaling_still_target_enemy(self):
        for sid in ('1061','1091'):
            self.assertEqual(self.p.skills[sid]['target'],'enemy')
            self.assertTrue(self.p.skills[sid]['damage'])

    def test_controller_uses_catalog_and_requires_identity(self):
        from swmanager.world_arena import catalog_decision
        f={'actor_com2us_id':18611,'actor_state':{'id':'a','hp':1},'allies':[{'id':'a','hp':1}],
           'enemies':[],'ready_skills':{'1197':True}}
        self.assertIsNone(catalog_decision(self.p,f))
        f.update(monster_identity_verified=True,combat_state_verified=True)
        d=catalog_decision(self.p,f);self.assertEqual(d.slot,3);self.assertIsNone(d.target_id)
    def test_controller_applies_fresh_provoke_target_mask(self):
        from swmanager.world_arena import catalog_decision
        f={'monster_identity_verified':True,'combat_state_verified':True,'actor_com2us_id':14712,
            'actor_state':{'id':'a','hp':1},'allies':[{'id':'a','hp':1}],
            'enemies':[{'id':'r','hp':1,'affinity':'red'},{'id':'g','hp':1,'affinity':'green'}],
            'ready_skills':{'1005':True,'1010':True},'valid_skill_targets':{'1005':['r'],'1010':[]},'provoked':True}
        d=catalog_decision(self.p,f);self.assertEqual((d.slot,d.target_id),(1,'r'))
