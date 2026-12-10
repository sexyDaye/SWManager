"""2026-12-10 11:25 all three accounts: the World Boss unknown-screen clock had started at 09:44, before the accounts
were paused for the game crashes and the players were moved to Android 15. After resuming, the first unknown frame
(the login mailbox closing) paused 'world_boss_screen_unverified' at once. A gap of more than 60 s without frames
(pause, restart, crash) starts a new count; a continuous unknown screen still pauses after 180 s."""
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from swmanager.vision import Observation
from swmanager.world_boss import WorldBossCycle, day


class Active(WorldBossCycle):
    active = True


class WorldBossUnknownClock(unittest.TestCase):
    def cycle(self):
        c = Active.__new__(Active)
        e = [threading.Event() for _ in range(3)]
        c.failed = []
        c.w = SimpleNamespace(id='account2', cfg={}, paused=e[0], emergency=e[1], stop=e[2], streak=2,
                              store=SimpleNamespace(unresolved=lambda a: [], flag=lambda *a: None), operation=None)
        c.task = {'enabled': True, 'phase': 'entry', 'id': 'x', 'day': day()}
        c.save = lambda: None
        c.fail = lambda r: c.failed.append(r) or True
        return c

    def tick_at(self, c, t):
        with patch('swmanager.world_boss.time.time', return_value=t):
            c.tick(Observation('unknown', {}, {}), t)

    def test_clock_from_before_a_pause_does_not_expire_on_the_first_frame(self):
        c = self.cycle()
        c.task['unknown_since'] = 1000.0; c.task['unknown_seen'] = 1010.0   # 09:44, then paused
        self.tick_at(c, 1000.0 + 100 * 60)                                  # 11:25 after resuming
        self.assertEqual(c.failed, [])
        self.assertEqual(c.task['unknown_since'], 1000.0 + 100 * 60)

    def test_old_saved_task_without_seen_time_also_restarts(self):
        c = self.cycle(); c.task['unknown_since'] = 1000.0
        self.tick_at(c, 9000.0)
        self.assertEqual(c.failed, [])

    def test_continuous_unknown_screen_still_fails_after_180s(self):
        c = self.cycle(); t = 5000.0
        while t <= 5000.0 + 185:
            self.tick_at(c, t); t += 5
        self.assertEqual(c.failed[:1], ['world_boss_screen_unverified'])


if __name__ == '__main__':
    unittest.main()
