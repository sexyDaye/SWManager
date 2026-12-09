import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import test_safety as fixture
from swmanager.reports import readable_summary
from swmanager.dashboard import Dashboard
from swmanager.windows_input import WindowsInputError
from swmanager.world_arena import Controller
from swmanager.world_arena_live import WorldCycle


class StartRequestTests(unittest.TestCase):
    def cycle(self):
        c=object.__new__(WorldCycle)
        c.w=SimpleNamespace(id='account2',cfg={'world_arena_validation_accounts':['account2']},history=[])
        c.task={};c.adapter=SimpleNamespace(offline_verified=True)
        c.runtime=SimpleNamespace(controller=Controller('account2',list('abcdefghij')))
        c.save=Mock();c.stopped=Mock(return_value=False)
        c.fresh_facts=Mock(side_effect=AssertionError('request must not capture outside worker transaction'))
        return c

    def test_start_intent_is_saved_without_touching_game_or_certifying_account(self):
        c=self.cycle();c.request_start()
        self.assertEqual(c.task['phase'],'starting')
        self.assertFalse(c.task['start_requested']['daily'])
        self.assertNotIn('live_verified',c.task)
        c.save.assert_called_once();c.fresh_facts.assert_not_called()

    def test_only_confirmed_accounts_can_request_daily_batch(self):
        c=self.cycle()
        with self.assertRaises(ValueError):c.request_start(True)
        c.task['live_verified']=True;c.request_start(True)
        self.assertTrue(c.task['start_requested']['daily'])

    def test_input_guard_failure_keeps_start_request_for_worker_retry(self):
        c=self.cycle();c.request_start()
        c.facts=Mock(return_value={'verified':True,'stage':'lobby'})
        c.request_validation=Mock(side_effect=WindowsInputError('windows_window_obscured'))
        with self.assertRaises(WindowsInputError):c.process_start(None,1.)
        self.assertIn('start_requested',c.task)
        c.request_validation=Mock(return_value='started')
        self.assertTrue(c.process_start(None,2.))
        self.assertNotIn('start_requested',c.task)
        self.assertEqual(c.w.history[-1][1],'started')

    def test_unknown_screen_never_drops_start_request_or_clicks(self):
        c=self.cycle();c.request_start()
        c.facts=Mock(return_value={'verified':False,'stage':'unknown'})
        c.request_validation=Mock()
        self.assertTrue(c.process_start(None,1.))
        self.assertIn('start_requested',c.task);c.request_validation.assert_not_called()

    def test_stop_cancels_queued_start(self):
        c=self.cycle();c.request_start();c.stop_validation()
        self.assertNotIn('start_requested',c.task)
        self.assertFalse(c.task['enabled'])

    def test_live_failure_blocks_every_start_path_even_with_old_verified_flags(self):
        c=self.cycle()
        c.task.update(automation_blocked=True,enabled=True,live_verified=True,runtime_revision=2)
        self.assertFalse(c.active)
        for start in (lambda:c.request_start(),lambda:c.request_start(True),c.request_validation,c.request_daily_run):
            with self.assertRaisesRegex(ValueError,'차단'):start()
        self.assertNotIn('start_requested',c.task)
        c.fresh_facts.assert_not_called()

    def test_blocked_desktop_start_cannot_release_emergency_stop(self):
        dashboard=object.__new__(Dashboard)
        dashboard.manager=SimpleNamespace(resume_worker=Mock())
        dashboard.async_call=lambda fn:fn()
        worker=SimpleNamespace(world_cycle=SimpleNamespace(task={'automation_blocked':True}))
        with self.assertRaisesRegex(ValueError,'차단'):dashboard.start_world_arena(worker)
        dashboard.manager.resume_worker.assert_not_called()

    def test_idle_rta_worker_observes_without_activating_its_window(self):
        f=fixture.SafetyTests();f.setUp();self.addCleanup(f.doCleanups)
        w=f.w;w.state='world_arena_lobby'
        image=f.adb.capture()
        f.adb.observe_passive=Mock(return_value=image)
        f.adb.observe=Mock(side_effect=AssertionError('idle RTA must not steal focus'))
        w.world_cycle=SimpleNamespace(active=False,task={},observe_preflight=Mock(return_value={'stage':'lobby','wings':30}))
        w.tick(1.)
        f.adb.observe_passive.assert_called_once()
        self.assertEqual(w.state,'world_arena_lobby')
        self.assertFalse(f.adb.taps)

    def test_idle_world_status_says_start_required_instead_of_running(self):
        s={'id':'account2','name':'2번 계정','state':'world_arena_lobby','paused':False,
           'last_seen':time.time(),'world_arena':{'enabled':False,'remaining':30}}
        summary=readable_summary(s)
        self.assertEqual(summary['headline'],'월드아레나 시작 대기')
        self.assertEqual(summary['badge'],'대기')
        self.assertIn('시작 버튼',summary['next_step'])


if __name__=='__main__':unittest.main()
