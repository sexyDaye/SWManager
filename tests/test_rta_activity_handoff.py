import copy
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swmanager.activity import ActivityTransition
from swmanager.reports import readable_summary, world_arena_visible
from swmanager.vision import Observation
from swmanager.world_arena import Controller
from swmanager.world_arena_live import WorldCycle
import test_safety as fixture


class ActivityExpiry(unittest.TestCase):
    def worker(self):
        store=Mock();store.unresolved.return_value=[];store.flag.return_value=None
        w=SimpleNamespace(id='account1',name='1번 계정',store=store,operation=None,
            remote_ticket=None,history=[],paused=threading.Event(),emergency=threading.Event(),
            stop=threading.Event(),resume=Mock(),pause=Mock(),finish_remote=Mock(),
            arena_cycle=SimpleNamespace(request=None),tower_cycle=SimpleNamespace(active=False),
            world_cycle=None)
        activity=ActivityTransition(w);w.activity=activity
        activity.task={'enabled':True,'id':'old','goal':'dimension:inferath','started':100.}
        activity.callback=Mock()
        return w,activity

    def test_expired_transition_retires_once_without_game_input_or_resume(self):
        w,a=self.worker();callback=a.callback
        with patch('swmanager.activity.time.time',return_value=3701.):
            self.assertTrue(a.tick(Observation('dungeon_home',{},{}),10.))
            self.assertFalse(a.tick(Observation('dungeon_home',{},{}),11.))
        self.assertFalse(a.active)
        self.assertEqual(a.task['status'],'failed')
        self.assertEqual(a.task['failure'],'activity_home_timeout')
        callback.assert_called_once()
        self.assertEqual(callback.call_args.args[:2],('old','failed'))
        w.resume.assert_not_called();w.pause.assert_not_called()
        self.assertEqual(len(w.history),1)

    def test_new_explicit_request_can_replace_expired_intent_without_extending_old_one(self):
        w,a=self.worker();old_callback=a.callback;new_callback=Mock()
        with patch('swmanager.activity.time.time',return_value=3701.):
            a.request('new','dungeon:dragon',new_callback)
        self.assertEqual(a.task['id'],'new');self.assertEqual(a.task['started'],3701.)
        self.assertEqual(old_callback.call_args.args[:2],('old','failed'))
        self.assertIs(a.callback,new_callback)
        w.resume.assert_called_once_with(allow_dungeon=True)

    def test_expiry_does_not_cancel_an_unrelated_remote_purchase_or_extend_its_deadline(self):
        w,a=self.worker();ticket={'id':'purchase-other','action':'purchase','expires':12.}
        w.remote_ticket=ticket
        with patch('swmanager.activity.time.time',return_value=3701.):
            self.assertTrue(a.tick(Observation('unknown',{},{}),10.))
        self.assertIs(w.remote_ticket,ticket);self.assertEqual(ticket['expires'],12.)
        w.finish_remote.assert_not_called();w.pause.assert_not_called();w.resume.assert_not_called()

    def test_only_own_synthetic_home_ticket_is_cancelled(self):
        w,a=self.worker();w.remote_ticket={'id':'home-account1','home_only':True,'expires':50.}
        with patch('swmanager.activity.time.time',return_value=3701.):a.retire_expired()
        w.finish_remote.assert_called_once()
        self.assertEqual(w.finish_remote.call_args.args[0],'cancelled')

    def test_manual_stop_and_unresolved_purchase_keep_existing_guards(self):
        for kind in ['paused','emergency','stop','purchase']:
            w,a=self.worker();cb=a.callback
            if kind=='purchase':w.store.unresolved.return_value=[('operation','purchase','uncertain')]
            else:getattr(w,kind).set()
            with patch('swmanager.activity.time.time',return_value=3701.):
                a.tick(Observation('dungeon_home',{},{}),10.)
            self.assertTrue(a.active);cb.assert_not_called();w.resume.assert_not_called()
            w.finish_remote.assert_not_called()

    def test_new_activity_revokes_entry_only_without_discarding_match_evidence(self):
        w,a=self.worker();a.task={}
        controller=Controller('account1',list('abcdefghij'));controller.budget.reserve('match',30)
        controller.data['pending_action']={'kind':'target','token':'uncertain','value':'enemy:0'}
        world=object.__new__(WorldCycle)
        world.task={'enabled':True,'start_requested':{'batch':30,'at':50},'automation_blocked':True,'live_verified':False}
        world.runtime=SimpleNamespace(controller=controller,pending=('pending-proof',),queue_blocked=False)
        world.save=Mock();w.world_cycle=world
        before=copy.deepcopy(controller.data)
        a.request('new','dungeon:dragon',Mock())
        self.assertNotIn('start_requested',world.task)
        self.assertTrue(world.task['no_more_matches']);self.assertTrue(world.runtime.queue_blocked)
        self.assertTrue(world.task['automation_blocked']);self.assertFalse(world.task['live_verified'])
        self.assertEqual(controller.data,before);self.assertEqual(world.runtime.pending,('pending-proof',))


class HandoffScheduling(unittest.TestCase):
    def setUp(self):
        self.f=fixture.SafetyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.w=self.f.w

    def test_new_dungeon_request_cancels_queued_rta_entry_even_on_village_state(self):
        w=self.w;w.state='dungeon_home'
        w.world_cycle=SimpleNamespace(active=False,task={'start_requested':{'batch':30}},stop_validation=Mock())
        w.activity.request=Mock();callback=Mock()
        w.start_remote('new','dungeon:dragon',callback)
        w.world_cycle.stop_validation.assert_called_once()
        w.activity.request.assert_called_once_with('new','dungeon:dragon',callback)
        self.assertFalse(self.f.adb.taps)

    def test_verified_idle_leave_gets_admission_before_old_active_rta_tick(self):
        w=self.w;w.activity.task={'enabled':True,'id':'new','goal':'dungeon:dragon','started':time.time()}
        w.daily_cycle.tick_image=Mock(return_value=False)
        w.world_cycle=SimpleNamespace(active=True,task={},leave_for_activity=Mock(return_value=True),tick=Mock())
        w.tick(1.)
        w.world_cycle.leave_for_activity.assert_called_once()
        w.world_cycle.tick.assert_not_called()
        self.assertFalse(self.f.adb.taps)

    def test_inflight_leave_rejection_still_services_current_match(self):
        w=self.w;w.activity.task={'enabled':True,'id':'new','goal':'dungeon:dragon','started':time.time()}
        w.daily_cycle.tick_image=Mock(return_value=False)
        w.world_cycle=SimpleNamespace(active=True,task={},leave_for_activity=Mock(return_value=False),tick=Mock(return_value=True))
        w.tick(1.)
        w.world_cycle.leave_for_activity.assert_called_once()
        w.world_cycle.tick.assert_called_once()

    def test_uncertain_runtime_input_cannot_leave_before_ack(self):
        world=object.__new__(WorldCycle);world.adapter=object()
        controller=Controller('account1',list('abcdefghij'))
        world.runtime=SimpleNamespace(controller=controller,pending=('close_result-proof',),dispatch=Mock())
        world.facts=Mock()
        self.assertFalse(world.leave_for_activity(None,1.))
        world.facts.assert_not_called();world.runtime.dispatch.assert_not_called()

    def test_stop_retains_current_result_ack_even_after_budget_has_settled(self):
        world=object.__new__(WorldCycle)
        controller=Controller('account1',list('abcdefghij'))
        controller.data['pending_action']={'kind':'close_result','value':None,'token':'match:close'}
        world.runtime=SimpleNamespace(controller=controller,pending=('close-result-proof',),queue_blocked=False)
        world.task={'enabled':True,'live_verified':False,'automation_blocked':False}
        world.save=Mock()
        world.stop_validation()
        self.assertTrue(world.task['enabled'])
        self.assertTrue(world.task['no_more_matches'])
        self.assertTrue(world.runtime.queue_blocked)
        self.assertEqual(world.runtime.pending,('close-result-proof',))
        self.assertEqual(controller.data['pending_action']['kind'],'close_result')
        self.assertFalse(world.task['live_verified'])
        controller.data['pending_action']=None;world.runtime.pending=None
        world.stop_validation()
        self.assertFalse(world.task['enabled'])

    def test_stopping_disabled_uncertain_task_does_not_enable_it(self):
        world=object.__new__(WorldCycle)
        controller=Controller('account1',list('abcdefghij'))
        controller.data['deferred_result']={'match_id':'match','result':'victory'}
        world.runtime=SimpleNamespace(controller=controller,pending=None,queue_blocked=False)
        world.task={'enabled':False,'live_verified':False,'automation_blocked':True}
        world.save=Mock()
        world.stop_validation()
        self.assertFalse(world.task['enabled']);self.assertTrue(world.task['automation_blocked'])
        self.assertIsNotNone(controller.data['deferred_result'])

    def test_idle_leave_does_not_bypass_manual_pause_or_unresolved_operation(self):
        for stopped,operations in [(True,[]),(False,[('o','purchase','uncertain')])]:
            world=object.__new__(WorldCycle);world.adapter=object()
            world.runtime=SimpleNamespace(controller=Controller('account1',list('abcdefghij')),pending=None,dispatch=Mock())
            world.w=SimpleNamespace(id='account1',operation=None,store=SimpleNamespace(unresolved=Mock(return_value=operations)))
            world.stopped=Mock(return_value=stopped);world.facts=Mock()
            self.assertFalse(world.leave_for_activity(None,1.))
            world.facts.assert_not_called();world.runtime.dispatch.assert_not_called()


class HandoffPresentation(unittest.TestCase):
    def status(self,**changes):
        return {'id':'account1','name':'1번 계정','state':'arena_battle','paused':False,'last_seen':time.time(),
                'activity_mode':'normal','world_arena':{'enabled':False,'phase':'halted','start_error':'월드아레나 날개가 없습니다.'},**changes}

    def test_old_rta_start_error_does_not_replace_actual_normal_arena(self):
        summary=readable_summary(self.status())
        self.assertNotIn('월드아레나',summary['title'])
        self.assertNotIn('날개가 없습니다',str(summary))

    def test_active_other_activity_wins_over_stale_rta_state_and_error(self):
        status=self.status(state='world_arena_starting',activity={'enabled':True,'goal':'dimension:inferath'})
        self.assertFalse(world_arena_visible(status))
        summary=readable_summary(status)
        self.assertNotIn('월드아레나',summary['title']);self.assertNotIn('날개가 없습니다',str(summary))

    def test_real_current_rta_start_failure_remains_visible(self):
        summary=readable_summary(self.status(state='world_arena_starting',paused=True,reason='world_arena_start_rejected'))
        self.assertIn('월드아레나',summary['title']);self.assertIn('날개가 없습니다',summary['detail'])

    def test_actual_unsettled_rta_stays_visible_during_new_activity_request(self):
        status=self.status(state='world_arena_turn',world_arena={'enabled':True},activity={'enabled':True,'goal':'dungeon:dragon'})
        self.assertTrue(world_arena_visible(status))


if __name__=='__main__':unittest.main()
