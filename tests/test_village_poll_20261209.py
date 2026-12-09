"""Idle village poll (2026-12-09 v1.1.1, design 39)."""
import threading
import time
import unittest
from types import SimpleNamespace

from swmanager.engine import Worker


def worker(**kw):
    w = SimpleNamespace(cfg={'poll_seconds': 1, 'active_poll_seconds': .1}, paused=threading.Event(),
                        emergency=threading.Event(), user_wait_reason='', world_cycle=None, state='dungeon_home',
                        dimension_cycle=SimpleNamespace(active=False), expected=None, operation=None, remote_ticket=None,
                        boot_preparing=False, history=[(time.time() - 60, 'tap')],
                        activity=SimpleNamespace(active=False), exploration_cycle=SimpleNamespace(active=True),
                        arena_cycle=SimpleNamespace(phase=None), account={}, crystal_blocked=False, last_energy=None)
    w.__dict__.update(kw)
    return w


class VillagePoll(unittest.TestCase):
    def test_idle_village_during_exploration_is_one_second(self):
        self.assertEqual(Worker.poll_delay(worker()), 1)

    def test_recent_input_or_expected_transition_stays_fast(self):
        self.assertEqual(Worker.poll_delay(worker(history=[(time.time() - 2, 'tap')])), .1)
        self.assertEqual(Worker.poll_delay(worker(expected={'running'})), .1)
        self.assertEqual(Worker.poll_delay(worker(operation='op')), .1)

    def test_world_arena_unchanged(self):
        self.assertEqual(Worker.poll_delay(worker(world_cycle=SimpleNamespace(active=True))), .05)


if __name__ == '__main__':
    unittest.main()
