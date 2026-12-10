"""2026-12-10 user: "튕겨서 재로그인하면 기존에 돌고있던 던전이나 수행했던게 아니라 A로 다시 돌아가서 처음부터
처리해야지 / 어제 예외방지 코드 놓어놓은것도 지금 보면 동작을 안하잖아".

1. A crash/stall restart (relogin fresh=True) drops the old game's jobs and arms the game-start order after the login.
2. A login tap refused before sending ('Device frame expired; no input sent') is looked at again instead of ending
   the whole relogin (all 12 crash relogins of 08:58-09:42 died on it).
3. One screen-pause list for the stall recovery and the startup helper; World Boss screen pauses are in it, the World
   Boss purchase pause is not."""
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_safety as fixture
from swmanager import relogin, morning_routine
from swmanager.state_reset import fresh_game
from swmanager.stall_recovery import RECOVERABLE, SCREEN_PAUSES


class FreshGame(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w

    def test_old_jobs_are_dropped_and_the_pause_is_left_to_the_caller(self):
        w = self.w
        w.pause('world_boss_screen_unverified')
        w.world_boss.task = {'enabled': True, 'phase': 'entry', 'unknown_since': 1.0}
        w.dimension_arena.task = {'enabled': True, 'phase': 'fight'}
        cb = Mock(); w.arena_cycle.set_phase('drain'); w.arena_cycle.request = {'id': 'a', 'callback': cb}
        cleared = fresh_game(w, 'test')
        self.assertFalse(w.world_boss.task['enabled']); self.assertNotIn('unknown_since', w.world_boss.task)
        self.assertFalse(w.dimension_arena.task['enabled'])
        self.assertIsNone(w.arena_cycle.request); self.assertEqual(cb.call_args[0][1], 'cancelled')
        self.assertIn('월드보스', cleared)
        self.assertTrue(w.paused.is_set())            # relogin / startup helper resume it

    def test_world_arena_batch_is_kept(self):
        w = self.w
        world = getattr(w, 'world_cycle', None)
        if world is None:
            self.skipTest('fixture has no world arena cycle')
        world.task['batch_request'] = {'id': 'b'}
        fresh_game(w, 'test')
        self.assertEqual(world.task.get('batch_request'), {'id': 'b'})


class FreshRelogin(unittest.TestCase):
    def setUp(self):
        relogin.RUNNING.clear()
        self.results = []

    def run_job(self, fresh, settings):
        flags = {}
        store = SimpleNamespace(unresolved=lambda account: [],
                                flag=lambda account, key, *value: flags.__setitem__(key, value[0]) if value else flags.get(key))
        paused = threading.Event(); paused.set()
        w = SimpleNamespace(id='account2', account={'summoner_name': '옥절'}, name='account2', store=store, paused=paused,
                            stop=threading.Event(), history=[], operation=None, boot_preparing=False,
                            control=threading.RLock())
        daily = SimpleNamespace(busy=set(), lock=threading.RLock(), stop=threading.Event(), launcher=None, settings=settings)
        m = SimpleNamespace(workers=[w], emergency=threading.Event(), cfg={'data_dir': '.'}, daily_startup=daily)
        m.resume_worker = Mock(side_effect=lambda worker: worker.paused.clear())
        order = []
        with patch('swmanager.startup_login.run', side_effect=lambda *a, **k: order.append('login')), \
                patch('swmanager.state_reset.fresh_game', side_effect=lambda worker, why: order.append('clear')):
            relogin.start(m, w, 'stall-1', lambda *r: self.results.append(r), fresh=fresh).join(5)
        return order, flags, m

    def test_stall_restart_clears_before_login_and_arms_the_order_after(self):
        order, flags, m = self.run_job(True, {'morning_routine': True})
        self.assertEqual(order, ['clear', 'login'])
        t = flags.get(morning_routine.FLAG)
        self.assertEqual(t['phase'], 'mailbox'); self.assertTrue(t['run_id'].startswith('relogin-'))
        self.assertEqual(self.results[-1][1], 'succeeded'); self.assertIn('접속 순서 처음부터', self.results[-1][2])
        m.resume_worker.assert_called_once()

    def test_plain_relogin_keeps_the_jobs(self):
        order, flags, _ = self.run_job(False, {'morning_routine': True})
        self.assertEqual(order, ['login']); self.assertNotIn(morning_routine.FLAG, flags)

    def test_order_off_only_clears(self):
        order, flags, _ = self.run_job(True, {'morning_routine': False})
        self.assertEqual(order, ['clear', 'login']); self.assertNotIn(morning_routine.FLAG, flags)


class RefusedTapIsRetried(unittest.TestCase):
    def test_frame_expired_tap_is_looked_at_again(self):
        import itertools, tempfile
        from pathlib import Path
        from PIL import Image
        from rta_local.device import DeviceError
        from swmanager.startup import StartupVision
        from swmanager.startup_login import run
        root = Path(__file__).resolve().parents[1]
        src = root / 'qa-native/startup-20261028'
        if not (src / 'title.png').exists():
            self.skipTest('real title capture not available')
        home = Image.new('RGB', (1000, 562), 'red')
        frames = [Image.open(src / 'title.png').convert('RGB').resize((1000, 562)), home]
        state = {'i': 0, 'refused': 0}
        taps = []

        def tap(xy):
            if state['refused'] == 0:
                state['refused'] += 1
                raise DeviceError('Device frame expired; no input sent')
            taps.append(xy); state['i'] += 1
        transport = SimpleNamespace(connect=lambda: None, capture=lambda: frames[state['i']], tap=tap)
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        w = SimpleNamespace(id='account1', account={'id': 'account1'}, name='1', control=threading.RLock(), history=[],
                            daily_startup={'run_id': 't'},
                            rec=SimpleNamespace(startup=StartupVision(root / 'profiles'),
                                                navigation=SimpleNamespace(facts=lambda image: {'state': 'dungeon_home', 'menu': 'basic'}
                                                                           if image is home else {})))
        counter = itertools.count()
        with patch('swmanager.startup_login.time.monotonic', side_effect=lambda: next(counter)):
            run(w, {'data_dir': temp.name}, lambda: True, Mock(), SimpleNamespace(wait=lambda s: False),
                transport=transport, run_id='t')
        self.assertEqual(state['refused'], 1)
        self.assertEqual(len(taps), 1)          # the start tap went through on the next look


class ScreenPauses(unittest.TestCase):
    def test_world_boss_screen_pauses_recover_purchase_does_not(self):
        for reason in ('world_boss_screen_unverified', 'world_boss_count_unverified', 'dungeon_change_interrupted',
                       'activity_unknown_screen', 'unknown_screen_persisted'):
            self.assertIn(reason, SCREEN_PAUSES)
        self.assertIs(SCREEN_PAUSES, RECOVERABLE)
        for reason in ('world_boss_purchase_unverified', 'reset_kept_unresolved_operation', 'crystal_shortage'):
            self.assertNotIn(reason, SCREEN_PAUSES)

    def test_startup_helper_no_longer_blocks_on_a_world_boss_screen_pause(self):
        from swmanager.daily_startup import DailyStartup
        d = DailyStartup.__new__(DailyStartup)
        d.settings = {'enabled': True, 'prepare_while_paused': True}
        d.stop = threading.Event(); d.cfg = {'data_dir': '.'}
        d.manager = SimpleNamespace(emergency=threading.Event())
        d.paused_login = lambda w: False
        paused = threading.Event(); paused.set()
        w = SimpleNamespace(id='account1', stop=threading.Event(), paused=paused, reason='world_boss_screen_unverified',
                            operation=None, account={},
                            store=SimpleNamespace(flag=lambda *a: None, unresolved=lambda a: []))
        with patch('swmanager.daily_startup.desktop_ready', return_value=True):
            self.assertEqual(d.blocked(w), '')
            w.reason = 'world_boss_purchase_unverified'
            self.assertIn('기존 중단 사유', d.blocked(w))


if __name__ == '__main__':
    unittest.main()
