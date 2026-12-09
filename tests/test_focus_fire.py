import json
import unittest
from rta_local.policy import dealer_ids
from unittest.mock import Mock, patch
from pathlib import Path

from rta_local.policy import LocalController, focus_target_order
from swmanager.skill_catalog import SkillPlanner, UnitState
from swmanager.world_arena import Action, catalog_decision
from swmanager.world_arena_runtime import LocalRunner, GuardedDispatcher


class FocusOrderTests(unittest.TestCase):
    def unit(self,id,hp,**kw):return UnitState(id,hp,uid='uid:'+id,**kw)
    def order(self,units,focus=None,**context):
        return focus_target_order(units,{'target_uid':focus,**context})

    # 2026-11-09 user policy: invincible skipped, defense break first, then lowest HP.
    def test_defense_break_beats_focus_but_hp_noise_never_moves_focus(self):
        a=self.unit('a',.6);b=self.unit('b',.45,debuffs={'Defense Break','Stun'})
        self.assertEqual(self.order([b,a],'uid:a')[0].id,'b')
        a=self.unit('a',.48);c=self.unit('c',.47,debuffs={'Stun'})
        self.assertEqual(self.order([c,a],'uid:a')[0].id,'a')

    def test_raw_arrow_reindex_follows_uid_not_old_ordinal(self):
        a=UnitState('enemy:0',.6,uid='track:b')
        b=UnitState('enemy:1',.5,uid='track:a')
        self.assertEqual(self.order([a,b],'track:a')[0].id,'enemy:1')

    def test_dead_or_unavailable_focus_yields_to_live_legal_enemy(self):
        for flags in ({'alive':False},{'selectable':False}):
            with self.subTest(flags=flags):
                self.assertEqual(self.order([self.unit('a',.1,**flags),self.unit('b',.8)],'uid:a')[0].id,'b')
        self.assertEqual(self.order([self.unit('b',.8)],'uid:a')[0].id,'b')

    def test_lowest_hp_enemy_is_finished_first(self):
        a=self.unit('a',.6);b=self.unit('b',.12)
        self.assertEqual(self.order([a,b],'uid:a')[0].id,'b')
        a.hp=.4
        self.assertEqual(self.order([a,b],'uid:a')[0].id,'b')
        a.hp=.7;b.hp=.2
        self.assertEqual(self.order([a,b],'uid:a')[0].id,'b')

    def test_invincibility_is_skipped_but_immunity_does_not_block_damage(self):
        a=self.unit('a',.6,buffs={'Invincibility'});b=self.unit('b',.8)
        context={'target_uid':'uid:a'}
        self.assertEqual(focus_target_order([a,b],context,{'roles':['attack']})[0].id,'b')
        self.assertEqual(focus_target_order([a,b],context,{'roles':['strip','attack']})[0].id,'b')
        a.buffs={'Immunity','Revenge'}
        self.assertEqual(focus_target_order([a,b],context,{'roles':['attack']})[0].id,'a')

    def test_species_priors_no_longer_override_lowest_hp(self):
        # 2026-11-25 user ("어떤거부터 죽일지 (ex딜러)"): an enemy dealer (Attack archetype)
        # now goes before a lower-HP non-dealer; a finishable (<=30%) enemy still goes first.
        traits={'14611':{'fragile_dps_prior':1.0}}
        a=self.unit('a',.7,com2us_id=14611,identity_verified=True);b=self.unit('b',.4)
        expected='a' if '14611' in dealer_ids() else 'b'
        self.assertEqual(self.order([a,b],traits=traits)[0].id,expected)
        b.hp=.25
        self.assertEqual(self.order([a,b],traits=traits)[0].id,'b')


class FocusDispatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import os
        cls.root=Path(os.environ.get('RTA_TEST_PROJECT_ROOT',str(Path(__file__).resolve().parents[1])))
        cls.planner=SkillPlanner.load(cls.root/'data-reference/swarfarm/catalog.json')

    def setUp(self):
        self.c=LocalController('account1',list('abcdefghij'),planner=self.planner)
        self.c.draft_policy=object() # Combat tests do not construct a draft model.
        self.c.budget.reserve('match',30)
        self.tap=Mock(return_value=True);self.fresh=None;self.clock=1.
        self.dispatch=GuardedDispatcher(lambda:self.fresh,self.tap,lambda:self.clock,lambda:False)
        self.reports=[];self.r=LocalRunner(self.c,self.dispatch,self.reports.append)

    def frame(self,t,**kw):
        return {**dict(account='account1',verified=True,captured_at=t,match_id='match',stage='turn',stage_id='turn1',own_turn=True,
            actor_id='a',actor_com2us_id=14712,monster_identity_verified=True,combat_state_verified=True,
            actor_state={'id':'a','hp':1},allies=[{'id':'a','hp':1}],
            enemies=[{'id':'enemy:0','uid':'track:0','hp':.6},{'id':'enemy:1','uid':'track:1','hp':.7}],
            ready_skills={'1005':True},valid_skill_targets={'1005':['enemy:0','enemy:1']},selected_skill=1,size=(1000,562),
            controls={'skill':{'1':[700,500]},'target':{'enemy:0':[100,100],'enemy:1':[300,100]}}),**kw}

    def step(self,frame,fresh=None):
        self.clock=frame['captured_at'];self.fresh=frame if fresh is None else fresh
        with patch('rta_local.policy.target_traits',return_value={}):return self.r.step(frame,self.clock)

    def test_focus_commits_only_after_accepted_enemy_dispatch(self):
        self.step(self.frame(1.))
        self.assertIsNone(self.c.data['focus_fire']['target_uid'])
        self.step(self.frame(1.1),self.frame(1.1,controls={}))
        self.assertIsNone(self.c.data['focus_fire']['target_uid'])
        self.step(self.frame(1.2))
        self.assertEqual(self.c.data['focus_fire']['target_uid'],'track:0')
        self.assertEqual(self.tap.call_count,2)

    def test_focus_tracks_fresh_dispatched_uid_and_rejects_changed_or_lost_uid(self):
        planned=self.frame(1.)
        for fresh_uid in ('different',None):
            with self.subTest(uid=fresh_uid):
                self.clock=1.;self.fresh=self.frame(1.,enemies=[{'id':'enemy:0','uid':fresh_uid,'hp':.6}])
                self.assertFalse(self.dispatch(Action('target','enemy:0','t'),planned))
                self.assertTrue(self.dispatch.target_list_changed)
        self.tap.assert_not_called()

    def test_success_callback_uses_fresh_binding_instead_of_old_planning_metadata(self):
        unbound=[{'id':'enemy:0','uid':None,'hp':.6}]
        self.step(self.frame(1.,enemies=unbound))
        self.step(self.frame(1.1,enemies=unbound),self.frame(1.1,enemies=[{'id':'enemy:0','uid':'fresh:0','hp':.6}]))
        self.assertEqual(self.c.data['focus_fire']['target_uid'],'fresh:0')
        self.assertEqual(self.tap.call_count,2)

    def test_legal_masks_and_provoke_win_over_focus(self):
        self.c.data['focus_fire']={'account':'account1','match_id':'match','target_uid':'track:0'}
        frame=self.frame(1.,provoked=True,valid_skill_targets={'1005':['enemy:1']})
        with patch('rta_local.policy.target_traits',return_value={}):
            self.c.plan(frame,1.)
            self.c.acknowledge(self.c.data['pending_action']['token'],True)
            action=self.c.plan(self.frame(1.1,provoked=True,valid_skill_targets={'1005':['enemy:1']}),1.1)
        self.assertEqual((action.kind,action.value),('target','enemy:1'))
        self.assertEqual(self.c.data['focus_fire']['target_uid'],'track:0') # Planning did not commit.

    def test_new_match_resets_memory_and_account_state_isolated(self):
        self.c.data['focus_fire']={'account':'account1','match_id':'old','target_uid':'track:1'}
        self.step(self.frame(1.))
        self.assertEqual(self.c.data['focus_fire'],{'account':'account1','match_id':'match','target_uid':None})
        other=LocalController('account2',list('abcdefghij'),planner=self.planner)
        self.assertNotIn('focus_fire',other.data)

    def test_ally_heal_does_not_change_damage_focus(self):
        original={'account':'account1','match_id':'match','target_uid':'track:1'}
        self.c.data['focus_fire']=dict(original)
        self.c.on_action_dispatched(Action('target','a','heal'),self.frame(1.))
        self.assertEqual(self.c.data['focus_fire'],original)

    def test_ambiguous_uid_is_not_persisted_as_raw_target_id(self):
        self.c.on_action_dispatched(Action('target','enemy:0','hit'),self.frame(1.,enemies=[{'id':'enemy:0','uid':None,'hp':.5}]))
        self.assertIsNone(self.c.data['focus_fire']['target_uid'])

    def test_skill_scoring_is_read_only_and_default_catalog_behavior_unchanged(self):
        frame=self.frame(1.)
        context={'target_uid':'track:1','traits':{}}
        focused=catalog_decision(self.planner,{**frame,'target_context':context})
        # 2026-11-27 (user: stop switching on small swings): .6 vs the .7 focus is ~7% apart (< 20%) -> focus kept
        self.assertEqual(focused.target_id,'enemy:1')
        self.assertEqual(context,{'target_uid':'track:1','traits':{}})
        self.planner.target_policy='affinity'
        self.assertEqual(catalog_decision(self.planner,frame).target_id,'enemy:0')

    def test_taor_crush_primary_target_keeps_focus_for_aoe(self):
        monster=self.planner.monsters['14611']
        sid=next(s for s in monster['active_skill_ids'] if self.planner.skills[str(s)]['name']=='Crush')
        frame=self.frame(1.,actor_com2us_id=14611,ready_skills={str(sid):True},
                         valid_skill_targets={str(sid):['enemy:0','enemy:1']},
                         target_context={'target_uid':'track:1','traits':{}})
        decision=catalog_decision(self.planner,frame)
        self.assertEqual((decision.skill_id,decision.target_id),(sid,'enemy:1'))  # focus kept (2026-11-27, 20% rule)


if __name__=='__main__':unittest.main()
