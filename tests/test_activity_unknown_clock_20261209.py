"""2026-12-09 19:46 account3(훈익): the activity's unknown-screen clock (unknown_since) was never cleared.
One animation frame of a forced-stop result paused 'activity_unknown_screen' because an earlier unknown frame
had started the clock 23 minutes before. The village now resets the clock like the other known screens."""
import time
import unittest
from unittest.mock import patch
from swmanager.vision import Observation
import test_safety as fixture


class ActivityUnknownClock(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.w.streak = 2
        self.w.rec.profile.setdefault('size', [1000, 562])
        self.w.activity.act = lambda *a, **k: True
        self.a = self.w.activity
        self.a.task = {'enabled': True, 'id': 'dimension-auto-a1', 'goal': 'dimension:karzhan',
                       'started': time.time(), 'dimension_auto': True}
        self.a.save()
        self.o = Observation('unknown', {}, {})

    def tick_at(self, t):
        with patch('swmanager.activity.time.time', return_value=t):
            self.a.tick(self.o, t)

    def test_village_resets_an_old_clock(self):
        self.a.task['unknown_since'] = 1000.0; self.a.save()
        village = Observation('dungeon_home', {'menu': 'basic', 'facility_button': [389, 372]}, {})
        with patch('swmanager.activity.time.time', return_value=2000.0):
            self.a.tick(village, 2000.0)
        self.assertNotIn('unknown_since', self.a.task)
        self.tick_at(1000.0 + 23 * 60)
        self.assertFalse(self.w.paused.is_set())
        self.assertEqual(self.a.task['unknown_since'], 1000.0 + 23 * 60)

    def test_continuous_unknown_screen_still_pauses_after_180s(self):
        t = 5000.0
        while t <= 5000.0 + 185:
            self.tick_at(t); t += 5
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.w.reason, 'activity_unknown_screen')


if __name__ == '__main__':
    unittest.main()
