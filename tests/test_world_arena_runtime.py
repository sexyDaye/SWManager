import copy
import unittest
from pathlib import Path
from swmanager.world_arena import Controller,Action
from swmanager.world_arena_runtime import LocalRunner,GuardedDispatcher
from swmanager.skill_catalog import SkillPlanner

ROOT=Path(__file__).resolve().parents[1]


class RuntimeTests(unittest.TestCase):
    def test_known_unsent_queue_releases_only_its_reservation(self):
        c=Controller('account1',list('abcdefghij'));persisted=[]
        r=LocalRunner(c,lambda *args:False,lambda *args:None,
                      lambda data:persisted.append(copy.deepcopy(data)) is None)
        f={'account':'account1','verified':True,'captured_at':1.,'match_id':'m','stage':'lobby','mode':'ranking','wings':30}
        self.assertIsNone(r.step(f,1.))
        self.assertIsNone(c.budget.data['pending']);self.assertIsNone(c.data['pending_action'])
        self.assertIsNotNone(persisted[0]['budget']['pending']);self.assertIsNone(persisted[-1]['budget']['pending'])
    def test_matchmaking_wait_does_not_report_a_missed_timed_turn(self):
        c=Controller('account1',list('abcdefghij'));alerts=[]
        r=LocalRunner(c,lambda *args:True,alerts.append,lambda data:True)
        f={'account':'account1','verified':True,'captured_at':1.,'match_id':'m','stage':'lobby','mode':'ranking','wings':30}
        self.assertEqual(r.step(f,1.).kind,'queue')
        r.step({**f,'verified':False,'stage':'matching','captured_at':3.},3.)
        self.assertFalse(alerts);self.assertFalse(r.queue_blocked)
    @classmethod
    def setUpClass(cls):cls.planner=SkillPlanner.load(ROOT/'data-reference/swarfarm/catalog.json')
    def setUp(self):
        self.c=Controller('account1',list('abcdefghij'),planner=self.planner)
        self.c.budget.reserve('match',30)
        self.sent=[];self.reports=[]
        self.r=LocalRunner(self.c,lambda action,frame:self.sent.append(action) is None,self.reports.append)
    def frame(self,t,stage='ban',**facts):
        return {'account':'account1','verified':True,'captured_at':t,'match_id':'match',
            'stage':stage,'stage_id':stage+'1','own_turn':True,**facts}
    def test_ban_prefers_any_leader_then_immediate_confirm(self):
        f=self.frame(1,opponent=list('fghij'),roster_identity_verified=True,
            monster_ids={'f':999999,'g':19114,'h':18611,'i':14415,'j':14712})
        a=self.r.step(f,1);self.assertEqual((a.kind,a.value),('ban','g'))
        a=self.r.step({**f,'captured_at':1.05,'selected_ban':'g','confirm_enabled':True},1.05)
        self.assertEqual(a.kind,'confirm_ban')
        self.assertLessEqual(1.05-1,.051)
    def test_own_multiple_leaders_select_one_and_confirm(self):
        f=self.frame(1,'leader',remaining=list('abcd'),roster_identity_verified=True,
            monster_ids={'a':14712,'b':19114,'c':18611,'d':14413})
        a=self.r.step(f,1);self.assertEqual((a.kind,a.value),('leader','b'))
        a=self.r.step({**f,'captured_at':1.05,'selected_leader':'b','confirm_enabled':True},1.05)
        self.assertEqual(a.kind,'confirm_leader')
    def test_dungeon_guild_leaders_not_own_arena_candidates(self):
        self.assertEqual(self.planner.leader_candidates([14712,21213],arena_only=True),[])
        self.assertEqual(self.planner.leader_candidates([14712,21213]),[14712,21213])
    def test_no_leader_ui_verified_captain(self):
        f=self.frame(1,'leader',remaining=list('abcd'),leader_eligible=[],leader_selectable=['c'])
        self.assertEqual(self.r.step(f,1).value,'c')
    def test_ban_without_leader_has_immediate_fallback(self):
        f=self.frame(1,opponent=list('fghij'),roster_identity_verified=True,monster_ids={})
        self.assertEqual(self.r.step(f,1).value,'f')
    def test_slow_ack_retries_only_proven_unapplied_confirm(self):
        f=self.frame(1,opponent=list('fghij'),selected_ban='f',confirm_enabled=True)
        a=self.r.step(f,1);self.assertEqual(a.kind,'confirm_ban')
        self.assertIsNone(self.r.step({**f,'captured_at':1.25},1.25))
        b=self.r.step({**f,'captured_at':1.3,'action_unapplied':a.token},1.3)
        self.assertEqual(a,b);self.assertEqual(self.r.metrics['retries'],1)
    def test_pick_confirmation_retries_once_from_unchanged_full_pick(self):
        f=self.frame(1.,'pick',own=list('abc'),opponent=list('fghi'),tentative=list('de'),
                     pick_count=2,confirm_enabled=True,controls={'confirm_pick':[60,20]})
        action=self.r.step(f,1.)
        self.assertEqual(action.kind,'confirm_pick')
        self.assertIsNone(self.r.step({**f,'captured_at':1.3},1.3))
        self.assertIsNone(self.r.step({**f,'verified':False,'stage':'draft_unknown','captured_at':1.48},1.48))
        self.assertEqual(self.r.step({**f,'captured_at':1.55},1.55),action)
        self.assertIsNone(self.r.step({**f,'captured_at':2.2},2.2))
        self.assertEqual(self.sent,[action,action])
        self.r.step({**f,'stage':'opponent_pick','own_turn':False,'captured_at':2.3},2.3)
        self.assertIsNone(self.r.pending)
        self.assertFalse(self.r.queue_blocked)

    def test_pick_confirm_changed_pick_key_does_not_ack_or_repeat(self):
        f=self.frame(1.,'pick',own=list('abc'),opponent=list('fghi'),tentative=list('de'),
                     pick_count=2,confirm_enabled=True,controls={'confirm_pick':[60,20]})
        action=self.r.step(f,1.)
        self.r.step({**f,'stage_id':'pick-flicker','captured_at':1.55},1.55)
        self.r.step({**f,'tentative':list('dg'),'captured_at':1.6},1.6)
        self.r.step({**f,'confirm_enabled':False,'captured_at':1.7},1.7)
        self.assertEqual(self.sent,[action])
        self.assertEqual(self.r.pending[0],action)

    def test_ambiguous_input_does_not_repeat_but_alerts_and_blocks_queue(self):
        f=self.frame(1,opponent=list('fghij'));self.r.step(f,1)
        self.r.step({**f,'captured_at':1.85},1.85)
        self.assertFalse(self.r.queue_blocked)
        self.r.step({**f,'captured_at':3.05},3.05)
        self.assertEqual(len(self.sent),1);self.assertTrue(self.r.queue_blocked)
        self.assertEqual(self.reports[0]['reason'],'input_ack_timeout')
    def test_retry_is_bounded(self):
        f=self.frame(1,opponent=list('fghij'));a=self.r.step(f,1)
        for t in (1.25,1.5,1.75,2):
            self.r.step({**f,'captured_at':t,'action_unapplied':a.token},t)
        self.assertEqual(len(self.sent),3);self.assertFalse(self.r.queue_blocked)
        self.r.step({**f,'captured_at':4},4)
        self.assertEqual(len(self.sent),3);self.assertTrue(self.r.queue_blocked)
    def test_fresh_new_turn_releases_target_ack(self):
        f=self.frame(1,'turn',actor_id='a',monster_identity_verified=True,combat_state_verified=True,
            actor_com2us_id=14712,actor_state={'id':'a','hp':1},allies=[{'id':'a','hp':1}],
            enemies=[{'id':'e','hp':1,'affinity':'green'}],ready_skills={'1005':True,'1010':True},
            valid_skill_targets={'1005':['e'],'1010':['e']})
        a=self.r.step(f,1);self.assertEqual((a.kind,a.value),('skill',2))
        a=self.r.step({**f,'captured_at':1.05,'selected_skill':2},1.05)
        self.assertEqual((a.kind,a.value),('target','e'))
        a=self.r.step({**f,'captured_at':1.1,'stage_id':'turn2'},1.1)
        self.assertEqual(a.kind,'skill')
    def test_target_layout_change_replans_without_replaying_or_blocking_next_match(self):
        from unittest.mock import Mock

        point = (20, 20)
        for repeated in (False, True):
            clock = [4.]
            fallback = self.frame(4., 'turn', actor_id='a', selected_skill=1,
                                  combat_state_verified=True, target_fallback='visible_enemy_hp',
                                  size=(100,100), controls={'target':{'enemy:hp:1':[10,10]}})
            arrow = {**fallback, 'target_fallback':None, 'controls':{'target':{'enemy:0':point}}}
            self.c.plan = Mock(side_effect=[Action('target','enemy:hp:1','fallback'),
                Action('target','enemy:hp:1' if repeated else 'enemy:0','retry')])
            self.c.data['pending_action'] = None
            tap = Mock(return_value=True)
            dispatch = GuardedDispatcher(lambda: {**arrow,'captured_at':clock[0]},
                                         tap, lambda:clock[0], lambda:False)
            alerts = []
            runner = LocalRunner(self.c, dispatch, alerts.append)
            runner.stage = runner.key(fallback)
            runner.started = runner.last_progress = 1.
            self.assertIsNone(runner.step(fallback, 4.))
            tap.assert_not_called()
            self.assertFalse(runner.queue_blocked)
            clock[0] = 5.6 if repeated else 5.2
            frame = fallback if repeated else arrow
            runner.step({**frame,'captured_at':clock[0]}, clock[0])
            self.assertEqual(runner.queue_blocked, repeated)
            if repeated:
                tap.assert_not_called()
                self.assertEqual(alerts[0]['reason'], 'guarded_input_blocked')
            else:
                tap.assert_called_once_with(point)
                self.assertFalse(alerts)

    def test_guarded_non_dispatch_replans_next_fresh_frame(self):
        self.r.dispatch=lambda a,f:False
        f=self.frame(1,opponent=list('fghij'));self.assertIsNone(self.r.step(f,1))
        self.assertIsNone(self.c.data['pending_action'])
        self.r.dispatch=lambda a,f:True
        self.assertEqual(self.r.step({**f,'captured_at':1.05},1.05).kind,'ban')
    def test_stale_frame_never_clicks(self):
        self.assertIsNone(self.r.step(self.frame(1,opponent=list('fghij')),1.3));self.assertEqual(self.sent,[])
    def test_same_frame_never_reused(self):
        f=self.frame(1,opponent=list('fghij'));self.r.step(f,1)
        self.assertIsNone(self.r.step(f,1.1));self.assertEqual(len(self.sent),1)
    def test_stop_and_opponent_turn_never_input(self):
        for flags in ({'paused':True},{'emergency':True},{'unresolved_transaction':True},{'own_turn':False}):
            self.assertIsNone(self.r.step(self.frame(1,opponent=list('fghij'),**flags),1))
    def test_restart_pending_action_not_replayed(self):
        self.c.data['pending_action']={'kind':'target','token':'unknown','value':'e'}
        self.assertIsNone(self.r.step(self.frame(1,opponent=list('fghij')),1))
        self.assertEqual(self.reports[0]['reason'],'unresolved_input_after_restart')

    def test_restart_queue_acknowledged_by_engraving_warning_20261216(self):
        # 09:35 account2: the queue tap was saved, the manager restarted on the engraving warning, and the dialog
        # was never answered. The warning of the same match proves the queue was accepted.
        self.c.data['pending_action']={'kind':'queue','token':'match:queue','value':None}
        f=self.frame(1,'engraving_warning',allow_incomplete_engraving=True,remember_state='unchecked',confirm_enabled=False)
        a=self.r.step(f,1)
        self.assertEqual(self.reports,[]);self.assertEqual(a.kind,'remember_notice')
        # another match's warning does not acknowledge it
        self.setUp();self.c.data['pending_action']={'kind':'queue','token':'other:queue','value':None}
        self.assertIsNone(self.r.step(f,1));self.assertEqual(self.reports[0]['reason'],'unresolved_input_after_restart')

    def test_lost_recognition_is_reported_instead_of_silent_wait(self):
        self.r.step(self.frame(1,opponent=list('fghij')),1)
        self.r.step({'account':'account1','verified':False,'captured_at':3.1},3.1)
        self.assertEqual(self.reports[0]['reason'],'screen_facts_unverified')
        self.assertTrue(self.r.queue_blocked)
    def test_no_queue_without_durable_reserve(self):
        c=Controller('account1',list('abcdefghij'))
        r=LocalRunner(c,lambda a,f:True,self.reports.append)
        f=self.frame(1,'lobby',wings=30,mode='ranking')
        self.assertIsNone(r.step(f,1));self.assertIsNone(c.budget.data['pending'])
    def test_durable_reserve_before_queue_input(self):
        order=[];c=Controller('account1',list('abcdefghij'))
        r=LocalRunner(c,lambda a,f:order.append('input') is None,self.reports.append,
            lambda data:order.append('persist') is None)
        self.assertEqual(r.step(self.frame(1,'lobby',wings=30,mode='ranking'),1).kind,'queue')
        self.assertEqual(order,['persist','input'])
    def test_basic_attack_after_policy_delay_still_requires_legal_target(self):
        f=self.frame(1,'turn',actor_id='a',monster_identity_verified=True,combat_state_verified=True,
            actor_com2us_id=14712,actor_state={'id':'a','hp':1},allies=[{'id':'a','hp':1}],
            enemies=[{'id':'e','hp':1,'affinity':'green'}],ready_skills={})
        self.assertIsNone(self.r.step(f,1))
        a=self.r.step({**f,'captured_at':1.5,'ready_skills':{'1005':True,'1010':True},
            'valid_skill_targets':{'1005':['e'],'1010':['e']}},1.5)
        self.assertEqual((a.kind,a.value),('skill',1))

    def test_late_valid_recovery_dispatches_before_reporting_no_action(self):
        f=self.frame(1,'turn',actor_id='a',monster_identity_verified=True,combat_state_verified=True,
            actor_com2us_id=14712,actor_state={'id':'a','hp':1},allies=[{'id':'a','hp':1}],
            enemies=[{'id':'e','hp':1,'affinity':'green'}],ready_skills={})
        self.assertIsNone(self.r.step(f,1))
        a=self.r.step({**f,'captured_at':3.1,'ready_skills':{'1005':True},
            'valid_skill_targets':{'1005':['e']}},3.1)
        self.assertEqual((a.kind,a.value),('skill',1))
        self.assertFalse(self.reports);self.assertFalse(self.r.queue_blocked)

    def test_failed_higher_skill_falls_back_to_basic_without_waiting_for_zero(self):
        f=self.frame(1,'turn',actor_id='a',monster_identity_verified=True,combat_state_verified=True,
            actor_com2us_id=14712,actor_state={'id':'a','hp':1},allies=[{'id':'a','hp':1}],
            enemies=[{'id':'e','hp':1,'affinity':'green'}],ready_skills={'1005':True,'1010':True},
            valid_skill_targets={'1005':['e'],'1010':['e']})
        a=self.r.step(f,1);self.assertEqual(a.value,2)
        basic=self.r.step({**f,'captured_at':1.5,'action_unapplied':a.token,
            'valid_skill_targets':{'1010':['e']}},1.5)
        self.assertEqual((basic.kind,basic.value),('skill',1))
        attack=self.r.step({**f,'captured_at':1.55,'selected_skill':1},1.55)
        self.assertEqual((attack.kind,attack.value),('target','e'))

    def test_selected_but_unready_skill_reselects_basic_before_target(self):
        f=self.frame(1,'turn',actor_id='a',monster_identity_verified=True,combat_state_verified=True,
            actor_com2us_id=14712,actor_state={'id':'a','hp':1},allies=[{'id':'a','hp':1}],
            enemies=[{'id':'e','hp':1,'affinity':'green'}],ready_skills={'1005':True,'1010':True},
            valid_skill_targets={'1005':['e'],'1010':['e']})
        self.assertEqual(self.r.step(f,1).value,2)
        self.assertIsNone(self.r.step({**f,'captured_at':1.5,'selected_skill':2,
            'ready_skills':{'1005':True,'1010':False},'valid_skill_targets':{'1010':['e']}},1.5))
        basic=self.r.step({**f,'captured_at':2.8,'selected_skill':2,
            'ready_skills':{'1005':True,'1010':False},'valid_skill_targets':{'1010':['e']}},2.8)
        self.assertEqual((basic.kind,basic.value),('skill',1))
        self.assertEqual([a.kind for a in self.sent],['skill','skill'])

    def test_target_click_never_retries_without_turn_ack(self):
        f=self.frame(1,'turn',actor_id='a',monster_identity_verified=True,combat_state_verified=True,
            actor_com2us_id=14712,actor_state={'id':'a','hp':1},allies=[{'id':'a','hp':1}],
            enemies=[{'id':'e','hp':1,'affinity':'green'}],ready_skills={'1005':True},
            valid_skill_targets={'1005':['e']})
        self.r.step(f,1)
        attack=self.r.step({**f,'captured_at':1.05,'selected_skill':1},1.05)
        self.r.step({**f,'captured_at':1.4,'selected_skill':1,'action_unapplied':attack.token},1.4)
        self.assertEqual([a.kind for a in self.sent],['skill','target'])

    def test_hp_fallback_tries_another_live_enemy_only_in_same_basic_turn(self):
        f=self.frame(1,'turn',actor_id='a',monster_identity_verified=True,combat_state_verified=True,
            actor_com2us_id=14712,actor_state={'id':'a','hp':1},allies=[{'id':'a','hp':1}],
            enemies=[{'id':'e','hp':.5,'affinity':'unknown'},{'id':'f','hp':1,'affinity':'unknown'}],
            ready_skills={'1005':True},valid_skill_targets={'1005':['e','f']},
            target_fallback='visible_enemy_hp',controls={'target':{'e':[10,10],'f':[20,10]}})
        self.r.step(f,1)
        first=self.r.step({**f,'captured_at':1.05,'selected_skill':1},1.05)
        self.assertEqual(first.value,'e')
        self.assertIsNone(self.r.step({**f,'captured_at':1.65,'selected_skill':1,'paused':True},1.65))
        other=self.r.step({**f,'captured_at':1.7,'selected_skill':1},1.7)
        self.assertEqual((other.kind,other.value),('target','f'))


class DispatchTests(unittest.TestCase):
    def test_notice_cannot_confirm_without_checked_remember_box(self):
        self.f.update(remember_state='unchecked')
        self.f['controls']={'confirm_notice':[412,390]}
        self.assertFalse(self.d(Action('confirm_notice',None,'n'),self.f));self.assertFalse(self.clicks)
        self.f['remember_state']='checked'
        self.assertTrue(self.d(Action('confirm_notice',None,'n'),self.f))
    def test_known_focus_rejection_is_not_an_uncertain_input(self):
        from swmanager.windows_input import WindowsInputError
        def blocked():raise WindowsInputError('windows_focus_changed')
        self.d.capture_facts=blocked
        self.assertFalse(self.d(Action('confirm_ban',None,'t'),self.f));self.assertFalse(self.clicks)
    def test_uncertain_mouse_send_is_never_retried_as_known_noop(self):
        from swmanager.windows_input import WindowsInputError
        def uncertain(point):raise WindowsInputError('windows_click_uncertain')
        self.d.tap=uncertain
        with self.assertRaisesRegex(WindowsInputError,'uncertain'):
            self.d(Action('confirm_ban',None,'t'),self.f)
    def setUp(self):
        self.f={'verified':True,'account':'account1','match_id':'m','stage':'ban','stage_id':'b',
            'own_turn':True,'captured_at':1,'size':[1000,562],'selected_ban':'e',
            'confirm_enabled':True,'controls':{'confirm_ban':[600,30]}}
        self.clicks=[];self.now=1
        self.d=GuardedDispatcher(lambda:self.f,lambda p:self.clicks.append(p) is None,lambda:self.now,lambda:False)
    def test_confirm_control_fresh_and_selected(self):
        self.assertTrue(self.d(Action('confirm_ban',None,'t'),copy.deepcopy(self.f)))
        self.assertEqual(self.clicks,[(600,30)])
    def test_selection_changed_before_confirm_blocks(self):
        planned=copy.deepcopy(self.f);self.f['selected_ban']='other'
        self.assertFalse(self.d(Action('confirm_ban',None,'t'),planned))
    def test_disabled_confirm_blocks(self):
        self.f['confirm_enabled']=False
        self.assertFalse(self.d(Action('confirm_ban',None,'t'),self.f))
    def test_opponent_turn_before_confirm_blocks(self):
        planned=copy.deepcopy(self.f);self.f['own_turn']=False
        self.assertFalse(self.d(Action('confirm_ban',None,'t'),planned))
    def test_no_guess_control(self):
        del self.f['controls'];self.assertFalse(self.d(Action('confirm_ban',None,'t'),self.f))
    def test_stale_control_blocks(self):
        self.now=1.3;self.assertFalse(self.d(Action('confirm_ban',None,'t'),self.f))
    def test_account_change_blocks(self):
        planned=copy.deepcopy(self.f);self.f['account']='account2'
        self.assertFalse(self.d(Action('confirm_ban',None,'t'),planned))
    def test_invalid_coordinates_block(self):
        for point in ([1000,0],[-1,0],[float('nan'),0],[True,2]):
            self.f['controls']['confirm_ban']=point
            self.assertFalse(self.d(Action('confirm_ban',None,'t'),self.f))


if __name__=='__main__':unittest.main()
