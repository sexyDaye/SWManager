"""2026-11-28 user: "전체 8시간 탐색전투 시작 카톡 관리자 둘다 버튼 … 크리스탈 제한없이 1회에 한해 … 다른 아레나나
월드보스 차원아레나 월드아레나 중 요청을 날릴수도있으니" (design 06).

No real purchase is ever made here: the fixture's fake device only records taps.
"""
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from swmanager import crystal_policy
from swmanager.store import Store
from swmanager.vision import Observation
import test_safety as fixture


class Grant(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(); self.addCleanup(self.d.cleanup)
        self.store = Store(Path(self.d.name) / 'l.db'); self.addCleanup(self.store.db.close)

    def test_grant_is_bound_used_once_and_never_global(self):
        crystal_policy.grant(self.store, 'a1', 'r1', 'exploration', source='owner', ttl=60)
        self.assertTrue(crystal_policy.granted(self.store, 'a1', 'exploration', 'r1'))
        self.assertFalse(crystal_policy.granted(self.store, 'a1', 'exploration', 'r2'))   # other request
        self.assertFalse(crystal_policy.granted(self.store, 'a2', 'exploration', 'r1'))   # other account
        self.assertFalse(crystal_policy.granted(self.store, 'a1', 'exploration', None))
        self.assertFalse(crystal_policy.allowed({}))                                       # global rule unchanged
        crystal_policy.consume(self.store, 'a1', 'r1')
        self.assertFalse(crystal_policy.granted(self.store, 'a1', 'exploration', 'r1'))   # one purchase only
        crystal_policy.revoke(self.store, 'a1', 'r1')
        self.assertIsNone(crystal_policy.current(self.store, 'a1'))
        with self.assertRaises(ValueError):
            crystal_policy.grant(self.store, 'a1', 'r3', 'dungeon', source='owner', ttl=60)

    def test_grant_expires(self):
        crystal_policy.grant(self.store, 'a1', 'r1', 'exploration', source='owner', ttl=60)
        with patch('swmanager.crystal_policy.time.time', return_value=time.time() + 61):
            self.assertFalse(crystal_policy.granted(self.store, 'a1', 'exploration', 'r1'))


class Request(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w
        self.w.account['exploration'] = {'target': 'chaos5', 'recharge_enabled': False}   # live config: off
        self.c = self.w.exploration_cycle
        self.results = []

    def cb(self, cid, status, detail):
        self.results.append((cid, status, detail))

    def frame(self, state, facts=None, now=0):
        self.f.rec.observation = Observation(state, facts or {}, {})
        self.w.tick(now); self.w.tick(now + .1)

    def test_running_timer_answers_at_once_without_grant(self):
        self.c.set_timer(running=True, remaining=5 * 3600, read_at=time.time(), source='ocr')
        self.assertEqual(self.c.request('r1', self.cb), 'running')
        self.assertEqual(self.results[0][1], 'succeeded')
        self.assertIn('이미 진행 중', self.results[0][2])
        self.assertIsNone(crystal_policy.current(self.w.store, self.w.id))
        self.assertIsNone(self.c.pending_request())

    def test_second_request_keeps_the_first(self):
        self.assertEqual(self.c.request('r1', self.cb), 'queued')
        self.assertEqual(self.c.request('r2', self.cb), 'kept')
        self.assertEqual(self.results[-1][1], 'cancelled')
        self.assertEqual(self.c.pending_request()['id'], 'r1')

    def test_waits_for_arena_and_world_boss_then_opens_at_idle_village(self):
        self.c.request('r1', self.cb)
        home = Observation('dungeon_home', {'menu': 'repeat', 'wings': 9, 'energy': 100}, {})
        self.w.streak = 2
        self.w.arena_cycle.phase = 'drain'
        self.assertFalse(self.c.request_tick(home))
        self.w.arena_cycle.phase = ''
        self.w.world_boss.task = {'enabled': True}
        self.assertFalse(self.c.request_tick(home))
        self.w.world_boss.task = {}
        self.assertTrue(self.c.request_tick(home))
        self.assertTrue(self.c.active)
        self.assertEqual(self.c.task['request_id'], 'r1')
        self.assertTrue(self.c.task['probe'])
        # automatic Arena (9 wings) does not displace the requested exploration
        self.assertFalse(self.c.release_for_arena(home))

    def test_shop_buys_once_only_when_short_and_only_with_the_grant(self):
        self.w.cfg['exploration_crystal_restart'] = False   # 12-04 14:0x standing permission off: grant only
        self.addCleanup(self.w.cfg.pop, 'exploration_crystal_restart', None)
        self.c.begin(); self.c.task.update(verified_raid_cost=450, phase='charge_check')
        shop = {'product': 'IV', 'gain': 500, 'price': 150, 'balance': 900, 'energy': 120, 'xy': [500, 300]}
        self.frame('exploration_shop', shop, 1)                          # no request -> crystals off
        self.assertEqual(self.w.last_action, 'close_exploration_shop')
        self.assertEqual(self.c.task.get('wait_reason'), 'crystal_spending_disabled')

        self.c.request('r1', self.cb)
        self.c.begin(); self.c.task.update(verified_raid_cost=450, phase='charge_check', request_id='r1')
        self.frame('exploration_shop', dict(shop, energy=460), 3)        # cost already covered
        self.assertEqual(self.w.last_action, 'close_exploration_shop')
        self.assertEqual(self.c.task['phase'], 'choose_raid')

        self.c.task.update(phase='charge_check'); self.c.save()
        self.frame('exploration_shop', shop, 5)                          # short -> select IV
        self.assertEqual(self.w.last_action, 'select_exploration_product_iv')
        self.frame('exploration_purchase', {'price': 150, 'gain': 500, 'balance': 900, 'energy': 120, 'xy': [586, 400]}, 7)
        self.assertEqual(self.w.last_action, 'confirm_exploration_purchase')
        self.assertFalse(crystal_policy.granted(self.w.store, self.w.id, 'exploration', 'r1'))   # used up
        self.assertFalse(self.w.crystal_spending_allowed())              # dungeon / Kakao charge still blocked

    def test_purchase_dialog_after_the_grant_is_used_is_cancelled(self):
        self.w.cfg['exploration_crystal_restart'] = False   # 12-04 14:0x standing permission off: grant only
        self.addCleanup(self.w.cfg.pop, 'exploration_crystal_restart', None)
        self.c.request('r1', self.cb)
        crystal_policy.consume(self.w.store, self.w.id, 'r1')
        self.c.begin(); self.c.task.update(verified_raid_cost=450, request_id='r1', product_verified=True)
        self.frame('exploration_purchase', {'price': 150, 'gain': 500, 'balance': 900, 'energy': 120, 'xy': [586, 400]}, 1)
        self.assertEqual(self.w.last_action, 'cancel_exploration_purchase')

    def test_started_run_finishes_the_request(self):
        self.c.request('r1', self.cb)
        self.c.begin(); self.c.task.update(request_id='r1', start_sent=True, start_at=time.time())
        self.frame('exploration_running', {'xy': [934, 80]}, 1)
        self.assertEqual(self.w.last_action, 'fold_exploration_running')
        self.assertEqual(self.results[-1][1], 'succeeded')
        self.assertIn('탐색 8시간 시작', self.results[-1][2])
        self.assertIsNone(self.c.pending_request())
        self.assertIsNone(crystal_policy.current(self.w.store, self.w.id))

    def test_exit_without_start_fails_the_request_with_reason(self):
        self.c.request('r1', self.cb)
        self.c.begin(); self.c.task.update(request_id='r1', phase='exit', funds_wait=True, wait_reason='insufficient_crystals')
        self.c.tick(Observation('dungeon_home', {'menu': 'repeat'}, {}), 1)
        self.assertEqual(self.results[-1][1], 'failed')
        self.assertIn('크리스탈 150개 미만', self.results[-1][2])
        self.assertIsNone(crystal_policy.current(self.w.store, self.w.id))

    def test_request_expires(self):
        self.c.request('r1', self.cb)
        with patch('swmanager.exploration.time.time', return_value=time.time() + 6 * 3600 + 5):
            self.c.request_tick(Observation('dungeon_home', {}, {}))
        self.assertEqual(self.results[-1][1], 'failed')
        self.assertIsNone(self.c.pending_request())

    def test_world_arena_batch_stops_after_match_and_resumes(self):
        calls = []
        world = SimpleNamespace(active=True, runtime=None,
                                task={'batch_request': {'id': 'b1', 'limit': 30}, 'day': '2026-11-28'},
                                stop_validation=lambda: calls.append('stop'), save=lambda: calls.append('save'))
        self.w.world_cycle = world
        with patch.object(self.w.activity, 'request', lambda cid, goal, cb, **k: calls.append(('home', goal))):
            self.w.start_remote('r1', 'exploration:start', self.cb)
        self.assertIn('stop', calls)
        self.assertIn(('home', 'home'), calls)
        self.assertEqual(self.w.store.flag(self.w.id, 'exploration_return_world')['batch_id'], 'b1')
        world.active = False
        self.c.finish_request('succeeded', '탐색 8시간 시작')
        self.assertTrue(world.task['enabled'])
        self.assertEqual(world.task['start_requested']['batch'], 30)
        self.assertFalse(self.w.store.flag(self.w.id, 'exploration_return_world'))


class Commands(unittest.TestCase):
    def test_parse_and_admission_beside_a_running_arena_request(self):
        from swmanager.remote import parse_command, RemoteCommands, command_label
        self.assertEqual(parse_command('2번 탐색 8시간 시작'), ('account2', 'exploration:start'))
        self.assertIn('1회', command_label('exploration:start'))
        with tempfile.TemporaryDirectory() as d:
            import threading
            w = SimpleNamespace(id='account1', cfg={}, account={})
            manager = SimpleNamespace(workers=[w], emergency=threading.Event())
            rc = RemoteCommands.__new__(RemoteCommands)
            import sqlite3
            rc.manager = manager; rc.lock = threading.RLock()
            rc.db = sqlite3.connect(str(Path(d) / 'c.db'), isolation_level=None)
            rc.db.execute('CREATE TABLE commands(id TEXT PRIMARY KEY, owner TEXT, account TEXT, action TEXT, expires REAL, status TEXT, detail TEXT)')
            rc.db.execute("INSERT INTO commands VALUES('x','o','account1','arena',?,'running','')", (time.time() + 300,))
            _, created = rc.queue_command('o', 'account1', 'exploration:start')
            self.assertTrue(created)
            _, again = rc.queue_command('local-dashboard', 'account1', 'exploration:start')
            self.assertFalse(again)                                                   # Kakao + dashboard dedup
            rc.db.execute("UPDATE commands SET status='running' WHERE action='exploration:start'")
            _, arena = rc.queue_command('o', 'account1', 'world_boss')               # not blocked by it
            self.assertTrue(arena)
            rc.db.close()

    def test_kakao_menu_has_the_button_within_three_cards(self):
        from swmanager.channel_menu import home, actions, account_branch
        reply = home()
        self.assertLessEqual(len(reply['template']['outputs']), 3)
        self.assertIn('전체 탐색 8시간 시작', [b['messageText'] for b in actions(reply)])



if __name__ == '__main__':
    unittest.main()


class Phrases(unittest.TestCase):
    """2026-11-28 18:45 user: "카톡으로 세계정 한번에 돌리는 멘트가 없는데?" """
    def test_all_account_phrases_and_chip(self):
        from types import SimpleNamespace as N
        from swmanager import channel_tools
        from swmanager.channel_menu import home
        queued = []
        workers = [N(id='account%d' % i, name='%d번' % i, account={}) for i in (1, 2, 3)]
        commands = N(manager=N(workers=workers),
                     queue_command=lambda owner, account, action: (queued.append((account, action)), (None, True))[1])
        for t in ('전체 탐색 8시간 시작', '전체 8시간 탐색전투 시작', '세계정 탐색 시작', '3계정 탐색전투 돌려줘', '모든 계정 탐색'):
            queued.clear()
            reply = channel_tools.handle(commands, 'owner', t)
            self.assertIsNot(reply, channel_tools.UNHANDLED, t)
            self.assertEqual(queued, [('account%d' % i, 'exploration:start') for i in (1, 2, 3)], t)
        chips = [q['messageText'] for q in home([N(id='account%d' % i) for i in (1, 2, 3)])['template']['quickReplies']]
        self.assertIn('전체 탐색 8시간 시작', chips)
        self.assertLessEqual(len(chips), 10)                 # Kakao quick-reply limit
