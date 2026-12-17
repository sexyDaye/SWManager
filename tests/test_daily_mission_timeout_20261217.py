"""2026-12-17 08:59 다에: daily-mission timeout pause must not re-pause right after resume.

The task kept its 08:48 start, so the resume and the manager restart paused again at once (daily_missions_unverified)
and the account stayed stuck. A timeout now ends this hour's check; a sent rune sale keeps its record.
"""
import threading
import time
import unittest
from types import SimpleNamespace

from swmanager.daily_missions import DailyMissionCycle, hour_slot


def fake(task):
    events = [threading.Event() for _ in range(3)]
    w = SimpleNamespace(id='account1', cfg={'mode': 'live'}, paused=events[0], emergency=events[1], stop=events[2],
                        world_cycle=None, operation=None, store=SimpleNamespace(unresolved=lambda wid: False),
                        expected='x', paused_reason=None)
    w.pause = lambda reason: (setattr(w, 'paused_reason', reason), w.paused.set())
    c = SimpleNamespace(w=w, task=task, options={'enabled': True},
                        extras=SimpleNamespace(complete_today=lambda: False, enabled=lambda: True,
                                               day=lambda: {'complete': False}),
                        vision=SimpleNamespace(screen=lambda image: None, rune=lambda image: {}), saved=[])
    c.save = lambda: c.saved.append(dict(c.task))
    return c


class Timeout(unittest.TestCase):
    def test_timeout_ends_this_hour_and_resume_runs_on(self):
        slot = hour_slot(timezone='Asia/Seoul')
        c = fake({'enabled': True, 'slot': slot, 'started': time.time() - 700, 'phase': 'route'})
        self.assertTrue(DailyMissionCycle.tick_image(c, None, time.time()))
        self.assertEqual(c.w.paused_reason, 'daily_missions_unverified')
        self.assertFalse(c.task['enabled'])
        self.assertEqual(c.task['last_slot'], slot)
        self.assertTrue(c.saved)
        # Resume: the same hour does not start (or pause) again.
        c.w.paused.clear(); c.w.paused_reason = None
        self.assertFalse(DailyMissionCycle.tick_image(c, None, time.time()))
        self.assertIsNone(c.w.paused_reason)

    def test_sent_sale_keeps_its_record(self):
        c = fake({'enabled': True, 'slot': 'x', 'started': time.time() - 700, 'phase': 'sale', 'sale_oid': 7})
        self.assertTrue(DailyMissionCycle.tick_image(c, None, time.time()))
        self.assertTrue(c.task['enabled'])
        self.assertEqual(c.task['sale_oid'], 7)
        self.assertGreater(c.task['started'], time.time() - 5)


if __name__ == '__main__':
    unittest.main()
