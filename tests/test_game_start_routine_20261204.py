"""User 2026-12-04 13:3x (all accounts): game start = mailbox -> exploration (one IV 500/150 grant) ->
Death B30 -> World Boss 3 -> Arena wings; World Boss checked every 2 hours; exploration every 10 minutes;
World Arena first, the rest continues afterwards. No real purchase is sent by these tests (fakes only)."""
import time
import unittest
from datetime import datetime as real_datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from swmanager import morning_routine as morning
from swmanager.vision import Observation
import test_morning_order_20261117 as order_fixture
import test_daily_startup_20261117 as startup_fixture
import test_safety as safety

ACCOUNTS = ('account1', 'account2', 'account3')
HOUR = 3600


class Order(unittest.TestCase):
    def worker(self, n):
        self.f = order_fixture.MorningOrder()
        return self.f.worker(n)

    def phase(self, w, name, **extra):
        t = morning.task(w); t.update({'phase': name, 'phase_at': time.time(), **extra}); morning.save(w, t)

    def home(self, **facts): return self.f.home(**facts)

    # -- mailbox ---------------------------------------------------------------------------------
    def test_mailbox_first_holds_village_then_exploration_all_accounts(self):
        for n in (1, 2, 3):
            w, order = self.worker(n)
            w.mailbox_cycle = SimpleNamespace(options={'enabled': True}, task={'last_slot': '2000-01-01T00'})
            w.remote_ticket = {'id': 'initial', 'initial': True, 'phase': 'requested', 'action': 'dungeon:death'}
            self.assertTrue(morning.tick(w, self.home(), 1))            # village held for the mailbox cycle
            self.assertIsNone(w.remote_ticket)                           # automatic first dungeon waits
            self.assertEqual(morning.task(w)['phase'], 'mailbox'); self.assertEqual(order, [])
            w.mailbox_cycle.task = {'enabled': True}
            self.assertFalse(morning.tick(w, self.home(), 2))           # mailbox owns the screen
            w.mailbox_cycle.task = {'enabled': False, 'finished': time.time(), 'note': 'hearts 400'}
            morning.tick(w, self.home(), 3)
            self.assertEqual(morning.task(w)['phase'], 'exploration')

    def test_mailbox_slot_already_done_or_timeout_moves_on(self):
        from swmanager.mailbox import hour_slot
        w, _ = self.worker(1)
        w.mailbox_cycle = SimpleNamespace(options={'enabled': True}, task={'last_slot': hour_slot(), 'finished': 1})
        morning.tick(w, self.home(), 1); self.assertEqual(morning.task(w)['phase'], 'exploration')
        w, _ = self.worker(2)
        w.mailbox_cycle = SimpleNamespace(options={'enabled': True}, task={})
        self.phase(w, 'mailbox', phase_at=time.time() - 400)
        morning.tick(w, self.home(), 1); self.assertEqual(morning.task(w)['phase'], 'exploration')

    # -- exploration -----------------------------------------------------------------------------
    def test_exploration_uses_one_game_start_request_and_waits_for_its_result(self):
        for n in (1, 2, 3):
            w, order = self.worker(n); self.phase(w, 'exploration')
            morning.tick(w, self.home(), 1); morning.tick(w, self.home(), 2)
            self.assertEqual(order, ['exploration'])                     # one request, not one per frame
            self.assertEqual(w.exploration_cycle.req['source'], 'game_start')
            self.assertEqual(morning.task(w)['phase'], 'exploration')
            w.exploration_cycle.complete('succeeded', '탐색 8시간 시작 · 크리스탈 150 사용(요청 1회 허가)')
            w.exploration_cycle.task = {}
            morning.tick(w, self.home(), 3)
            t = morning.task(w); self.assertEqual(t['phase'], 'dungeon'); self.assertIn('탐색 8시간 시작', t['detail'])

    def test_existing_owner_request_is_waited_for_not_duplicated(self):
        w, order = self.worker(1); self.phase(w, 'exploration'); ex = w.exploration_cycle
        def kept(cid, callback, *, source):
            order.append('exploration'); callback(cid, 'cancelled', '이미 접수된 탐색 8시간 요청이 진행 중입니다'); return 'kept'
        ex.request = kept; ex.req = {'id': 'owner'}
        morning.tick(w, self.home(), 1)
        self.assertEqual(morning.task(w)['phase'], 'exploration')
        ex.req = None; ex.task = {}
        morning.tick(w, self.home(), 2); self.assertEqual(morning.task(w)['phase'], 'dungeon')

    def test_refused_request_lost_callback_and_timeout_never_stop_the_order(self):
        w, _ = self.worker(1); self.phase(w, 'exploration')
        w.exploration_cycle.request = Mock(side_effect=ValueError('미확인 구매·판매를 먼저 확인해 주세요.'))
        morning.tick(w, self.home(), 1); morning.tick(w, self.home(), 2)
        self.assertEqual(morning.task(w)['phase'], 'dungeon')
        w, _ = self.worker(2); self.phase(w, 'exploration', exploration_request='r', exploration_request_at=time.time() - 60)
        morning.tick(w, self.home(), 1); self.assertEqual(morning.task(w)['phase'], 'dungeon')     # restart lost callback
        w, _ = self.worker(3); self.phase(w, 'exploration', exploration_request='r', exploration_request_at=time.time(),
                                          phase_at=time.time() - 26 * 60)
        w.exploration_cycle.req = {'id': 'r'}
        morning.tick(w, self.home(), 1); self.assertEqual(morning.task(w)['phase'], 'dungeon')

    # -- dungeon batch -> World Boss -------------------------------------------------------------
    def test_world_boss_waits_for_the_thirty_run_batch_then_starts(self):
        for n in (1, 2, 3):
            w, order = self.worker(n); self.phase(w, 'dungeon_wait')
            running = self.f.running()
            morning.tick(w, running, 1, repeat_progress={'total': 30})
            morning.tick(w, self.home(battle_button=[1, 2]), 2)          # folded, still running
            self.assertEqual(order, [])
            morning.tick(w, self.home(idle_facility_verified=True), 3)   # batch over, idle village
            self.assertEqual(order, ['world_boss'])
            self.assertAlmostEqual(w.store.flag(w.id, 'world_boss_check_at'), time.time(), delta=5)
            morning.tick(w, self.home(), 4)
            self.assertEqual(morning.task(w)['phase'], 'arena'); self.assertIn('월드보스', morning.task(w)['detail'])

    def test_ninety_minutes_without_a_gap_goes_to_world_boss_anyway(self):
        w, order = self.worker(1); self.phase(w, 'dungeon_wait', phase_at=time.time() - 91 * 60)
        morning.tick(w, self.f.running(), 1, repeat_progress={'total': 30})
        self.assertEqual(order, ['world_boss'])

    def test_world_boss_done_or_unavailable_is_skipped_without_input(self):
        w, order = self.worker(1); self.phase(w, 'world_boss')
        w.world_boss = SimpleNamespace(active=False, daily=lambda: {'played': 3}, available_info=lambda: None)
        morning.tick(w, self.home(), 1)
        self.assertEqual(morning.task(w)['phase'], 'arena'); self.assertEqual(order, [])
        w, order = self.worker(2); self.phase(w, 'world_boss')
        w.world_boss = SimpleNamespace(active=False, daily=lambda: {'played': 1},
                                       available_info=lambda: {'at': time.time() + 1800, 'reason': 'not_spawned'})
        morning.tick(w, self.home(), 1)
        self.assertEqual(morning.task(w)['phase'], 'arena'); self.assertIn('부터 가능', morning.task(w)['detail'])
        self.assertEqual(order, [])

    def test_world_boss_failure_moves_on_to_arena(self):
        w, order = self.worker(3); self.phase(w, 'world_boss')
        def refused(cid, action, callback): order.append(action); callback(cid, 'cancelled', '크리스탈 사용 안 함 · 번개 부족 · 남은 횟수 유지')
        w.start_remote = Mock(side_effect=refused)
        morning.tick(w, self.home(), 1); morning.tick(w, self.home(), 2)
        self.assertEqual(morning.task(w)['phase'], 'arena')
        w, order = self.worker(1); self.phase(w, 'world_boss', boss_tries=3)
        morning.tick(w, self.home(), 1); self.assertEqual(morning.task(w)['phase'], 'arena'); self.assertEqual(order, [])

    # -- arena / retries / world arena -----------------------------------------------------------
    def test_arena_failure_is_retried_then_order_ends_not_review(self):
        w, order = self.worker(2); self.phase(w, 'arena')
        for attempt in range(1, 4):
            t = morning.task(w); t['arena_retry_at'] = 0; morning.save(w, t)
            morning.tick(w, self.home(), attempt)
            self.assertEqual(w.arena_cycle.start_request.call_count, attempt)
            cid, callback = w.arena_cycle.request['id'], w.arena_cycle.request['callback']
            w.arena_cycle.request = None
            callback(cid, 'failed', '관리 중단 · worker_error:InputUncertain')
            if attempt < 3: self.assertEqual(morning.task(w)['phase'], 'arena')
        self.assertEqual(morning.task(w)['phase'], 'done')

    def test_world_arena_goes_first_and_order_continues_afterwards(self):
        for n in (1, 2, 3):
            w, order = self.worker(n); self.phase(w, 'world_boss')
            w.world_cycle = SimpleNamespace(active=True, task={})
            self.assertFalse(morning.tick(w, self.home(), 1)); self.assertEqual(order, [])
            w.world_cycle = SimpleNamespace(active=False, task={'start_requested': {'batch': 30}})
            self.assertFalse(morning.tick(w, self.home(), 2)); self.assertEqual(order, [])
            w.world_cycle = SimpleNamespace(active=False, task={})
            morning.tick(w, self.home(), 3); self.assertEqual(order, ['world_boss'])

    def test_dungeon_start_failures_skip_to_world_boss_and_old_order_expires(self):
        w, order = self.worker(1); self.phase(w, 'dungeon', dungeon_attempts=3)
        morning.tick(w, self.home(), 1); self.assertEqual(morning.task(w)['phase'], 'world_boss')
        w, order = self.worker(2); t = morning.task(w); t['started'] = time.time() - 7 * HOUR; morning.save(w, t)
        self.assertFalse(morning.tick(w, self.home(), 1))
        self.assertEqual(morning.task(w)['phase'], 'expired'); self.assertEqual(order, [])


class LoginArmsAtAnyHour(unittest.TestCase):
    def setUp(self):
        f = startup_fixture.DailyStartupTests(); f.setUp(); self.addCleanup(f.doCleanups)
        self.service, self.launcher, self.workers, self.store = f.service, f.launcher, f.workers, f.store

    def test_every_game_login_arms_the_order_even_in_the_afternoon(self):
        self.service.settings.update(prepare_while_paused=True, morning_routine=True)
        self.launcher.last_open_launched = True

        class Afternoon(real_datetime):
            @classmethod
            def now(cls, tz=None): return real_datetime(2026, 12, 4, 15, 0, tzinfo=tz)
        with patch('swmanager.daily_startup.datetime', Afternoon), patch('swmanager.startup_login.run'):
            for w in self.workers: self.service.prepare(w, '2026-12-04')
        for w in self.workers:
            t = self.store.flag(w.id, 'morning_routine')
            self.assertEqual((t['phase'], t['day']), ('mailbox', '2026-12-04'), w.id)

    def test_running_game_on_manager_restart_does_not_arm(self):
        self.service.settings.update(prepare_while_paused=True, morning_routine=True)
        self.launcher.last_open_launched = False
        with patch('swmanager.startup_login.run'):
            for w in self.workers: self.service.prepare(w, '2026-12-04')
        for w in self.workers: self.assertIsNone(self.store.flag(w.id, 'morning_routine'))


class WorldBossTwoHourCheck(unittest.TestCase):
    def setUp(self):
        self.f = safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def ready(self, account):
        w = self.f.worker(account)[0]; w.streak = 2; w.expected = None
        w.store.flag(w.id, 'world_boss_auto', True)
        w.store.flag(w.id, 'world_boss_check_at', 0)   # never checked (the store is shared per account id)
        return w

    def test_due_check_starts_from_an_idle_village_or_a_finished_batch_all_accounts(self):
        for account in ACCOUNTS:
            for state, facts in (('dungeon_home', {'menu': 'basic'}), ('finished', {'battle_supported': True})):
                w = self.ready(account)
                with patch.object(w, 'start_remote') as start:
                    self.assertTrue(w.world_boss.maybe_auto(Observation(state, facts, {}), 1))
                self.assertEqual(start.call_args.args[1], 'world_boss')
                self.assertAlmostEqual(w.store.flag(w.id, 'world_boss_check_at'), time.time(), delta=5)

    def test_two_hours_between_checks(self):
        w = self.ready('account2'); home = Observation('dungeon_home', {'menu': 'basic'}, {})
        w.store.flag(w.id, 'world_boss_check_at', time.time() - 1.5 * HOUR)
        with patch.object(w, 'start_remote') as start:
            self.assertFalse(w.world_boss.maybe_auto(home, 1)); start.assert_not_called()
            w.store.flag(w.id, 'world_boss_check_at', time.time() - 2 * HOUR - 5)
            self.assertTrue(w.world_boss.maybe_auto(home, 2)); start.assert_called_once()

    def test_running_batch_waits_up_to_an_hour(self):
        w = self.ready('account3'); c = w.world_boss
        busy = Observation('dungeon_home', {'menu': 'repeat', 'battle_button': [1, 2]}, {})
        running = Observation('running', {'dungeon': 'death', 'difficulty': 'hard', 'battle_supported': True}, {})
        with patch.object(w, 'start_remote') as start:
            self.assertFalse(c.maybe_auto(busy, 1)); self.assertFalse(c.maybe_auto(running, 2)); start.assert_not_called()
            c.due_since = time.time() - HOUR - 1
            self.assertTrue(c.maybe_auto(running, 3)); start.assert_called_once()

    def test_pause_during_world_boss_keeps_daily_auto_explicit_stop_turns_it_off(self):
        # 2026-12-04 16:09 옥절: a plain pause during the 2-hour check switched the daily auto off.
        for account in ACCOUNTS:
            for action, auto_after in (('pause', True), ('world_boss:stop', False)):
                w = self.ready(account); c = w.world_boss; done = []
                c.start('wb-' + action, lambda *a: None)
                c.stop('stop-' + action, lambda *a: done.append(a), pause=action == 'pause')
                c.finish()
                self.assertEqual(bool(w.store.flag(w.id, 'world_boss_auto')), auto_after, (account, action))
                self.assertEqual(done[-1][1], 'succeeded')

    def test_done_auto_off_world_arena_and_game_start_order_do_not_start(self):
        home = Observation('dungeon_home', {'menu': 'basic'}, {})
        for case in ('done', 'off', 'world', 'order', 'paused'):
            w = self.ready('account1')
            if case == 'done': w.store.flag(w.id, 'world_boss_daily', {'day': __import__('swmanager.world_boss', fromlist=['day']).day(), 'played': 3})
            elif case == 'off': w.store.flag(w.id, 'world_boss_auto', False)
            elif case == 'world': w.world_cycle = SimpleNamespace(active=True, task={})
            elif case == 'order': w.store.flag(w.id, 'morning_routine', {'phase': 'dungeon_wait'})
            else: w.store.flag(w.id, 'manual_pause', 'user_pause')
            with patch.object(w, 'start_remote') as start:
                self.assertFalse(w.world_boss.maybe_auto(home, 1), case)
            start.assert_not_called()


class ExplorationTenMinuteCheck(unittest.TestCase):
    def setUp(self):
        self.f = safety.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)

    def test_reading_older_than_ten_minutes_is_checked_again_all_accounts(self):
        for account in ACCOUNTS:
            c = self.f.worker(account)[0].exploration_cycle; now = time.time()
            c.set_timer(running=True, remaining=5 * HOUR, read_at=now - 9 * 60)
            self.assertIsNone(c.probe_urgency(now))
            c.set_timer(running=True, remaining=5 * HOUR, read_at=now - 11 * 60)
            self.assertEqual(c.probe_urgency(now), 'urgent')
            c.set_timer(running=True, remaining=None, read_at=0, ocr_failed_at=now - 5 * 60)
            self.assertEqual(c.probe_urgency(now), 'wait')
            self.assertEqual(c.probe_urgency(now + 6 * 60), 'urgent')

    def test_owner_request_still_trusts_a_two_hour_old_running_reading(self):
        w = self.f.worker('account2')[0]; w.account['exploration'] = {'target': 'chaos5'}
        c = w.exploration_cycle; now = time.time()
        c.set_timer(running=True, remaining=4 * HOUR, read_at=now - 30 * 60, source='ocr')
        done = Mock()
        self.assertEqual(c.request('r1', done, source='game_start'), 'running')
        self.assertEqual(done.call_args.args[1], 'succeeded'); self.assertIn('이미 진행 중', done.call_args.args[2])
        self.assertIsNone(w.store.flag(w.id, 'crystal_grant') or None)


if __name__ == '__main__':
    unittest.main()
