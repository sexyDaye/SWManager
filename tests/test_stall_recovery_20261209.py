"""Unified stall recovery (2026-12-09, design 37)."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from swmanager import stall_recovery as sr


class Store:
    def __init__(self):
        self.flags = {}
        self.rows = []

    def flag(self, account, name, *value):
        return self.flags.get(name)

    def unresolved(self, account):
        return self.rows


def worker(reason='unknown_screen_persisted', paused=True):
    w = SimpleNamespace(id='account1', name='다에', history=[], paused=threading.Event(), stop=threading.Event(),
                        reason=reason, store=Store(), operation=None, boot_preparing=False, last_seen=None,
                        last_image=None, world_cycle=None, account={'id': 'account1'})
    if paused:
        w.paused.set()
    return w


def manager(tmp, *workers, **cfg):
    return SimpleNamespace(cfg={'data_dir': tmp, **cfg}, emergency=threading.Event(), workers=list(workers),
                           daily_startup=None, store=None, notifier=None)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.started = []

    def watch(self, *workers, **cfg):
        watch = sr.Watch(manager(self.tmp, *workers, **cfg))
        watch._restart_job = lambda w, why: self.started.append((w.id, why))
        return watch

    def feed(self, watch, w, now, colours):
        """Observe frames 60 s apart ending at `now` (seen by the paused worker's recovery checks)."""
        t = now - 60 * (len(colours) - 1)
        for c in colours:
            w.last_seen, w.last_image = t, Image.new('RGB', (192, 108), c)
            watch.sample(w)
            t += 60


class PausedStall(Base):
    def paused(self, w, minutes, now):
        w.history.append((now - minutes * 60, '정지: ' + w.reason))

    def test_restart_after_ten_minutes_on_a_static_screen(self):
        w = worker(); now = time.time(); w2 = self.watch(w)
        self.paused(w, 11, now); self.feed(w2, w, now, [(10, 10, 10)] * 3)
        self.assertEqual(w2.check(w, now), 'restart')
        self.assertEqual(self.started[0][0], 'account1')

    def test_not_before_ten_minutes(self):
        w = worker(); now = time.time(); w2 = self.watch(w)
        self.paused(w, 5, now); self.feed(w2, w, now, [(10, 10, 10)] * 3)
        self.assertIsNone(w2.check(w, now))

    def test_changing_screen_means_someone_may_be_playing(self):
        w = worker(); now = time.time(); w2 = self.watch(w)
        self.paused(w, 30, now); self.feed(w2, w, now, [(10, 10, 10), (200, 200, 200), (10, 10, 10)])
        self.assertIsNone(w2.check(w, now))
        self.assertEqual(self.started, [])

    def test_manual_pause_sale_and_purchase_are_never_restarted(self):
        now = time.time()
        for setup in ('manual', 'operation', 'unresolved', 'reason'):
            w = worker('sale_result_uncertain:x' if setup == 'reason' else 'unknown_screen_persisted')
            w2 = self.watch(w)
            if setup == 'manual': w.store.flags['manual_pause'] = 'user_pause'
            if setup == 'operation': w.operation = 'op1'
            if setup == 'unresolved': w.store.rows = [('op', 'purchase')]
            self.paused(w, 30, now); self.feed(w2, w, now, [(10, 10, 10)] * 3)
            self.assertIsNone(w2.check(w, now), setup)
        self.assertEqual(self.started, [])

    def test_switch_off(self):
        w = worker(); now = time.time(); w2 = self.watch(w, stall_recovery_enabled=False)
        self.paused(w, 30, now); self.feed(w2, w, now, [(10, 10, 10)] * 3)
        self.assertIsNone(w2.check(w, now))

    def test_gap_and_daily_limit(self):
        w = worker(); now = time.time(); w2 = self.watch(w)
        self.paused(w, 30, now); self.feed(w2, w, now, [(10, 10, 10)] * 3)
        self.assertEqual(w2.check(w, now), 'restart')
        w2.busy.clear()
        self.assertIsNone(w2.check(w, now + 600))            # 10 min later: gap
        rows = w2.load(); rows['account1'] = [dict(r, at=now - 7200 - i) for i, r in enumerate(rows['account1'] * 3)]
        w2.save(rows)
        self.assertIsNone(w2.check(w, now + 60))             # three today: daily limit
        self.assertEqual(len(self.started), 1)


class WorldArenaResult(Base):
    def cycle(self, pending=True):
        controller = SimpleNamespace(data={'pending_action': None, 'acked': ['m1:pick', 'm1:close']},
                                     budget=SimpleNamespace(data={'pending': {'id': 'm1'} if pending else None}))
        return SimpleNamespace(active=True, last_facts={'stage': 'result'}, runtime=SimpleNamespace(controller=controller))

    def test_close_again_up_to_three_times(self):
        w = worker(paused=False); w.world_cycle = self.cycle(); w2 = self.watch(w); now = time.time()
        w.history.append((now - 120, 'world_arena_close_result'))
        acked = w.world_cycle.runtime.controller.data['acked']
        for n in range(3):
            self.assertEqual(w2.check(w, now), 'result_retry')
            self.assertNotIn('m1:close', acked)
            acked.append('m1:close')                          # the worker tapped again
        self.assertIsNone(w2.check(w, now))
        self.assertIn('m1:close', acked)

    def test_settled_match_is_not_reopened(self):
        w = worker(paused=False); w.world_cycle = self.cycle(pending=False); w2 = self.watch(w); now = time.time()
        w.history.append((now - 120, 'world_arena_close_result'))
        self.assertIsNone(w2.check(w, now))

    def test_recent_action_waits(self):
        w = worker(paused=False); w.world_cycle = self.cycle(); w2 = self.watch(w); now = time.time()
        w.history.append((now - 30, 'world_arena_close_result'))
        self.assertIsNone(w2.check(w, now))

    def test_restart_when_still_open_after_ten_minutes(self):
        w = worker(paused=False); w.world_cycle = self.cycle(); w2 = self.watch(w); now = time.time()
        w.history.append((now - 700, 'world_arena_close_result'))
        w2.retries['account1'] = {'m1:close': 3}
        self.feed(w2, w, now, [(10, 10, 10)] * 3)
        self.assertEqual(w2.check(w, now), 'restart')


if __name__ == '__main__':
    unittest.main()
