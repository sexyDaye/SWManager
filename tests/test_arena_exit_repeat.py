"""2026-11-09: a second 'Back' 0.8s after the first landed on the village Shop button."""
import unittest
from swmanager.vision import Observation
import test_safety as fixture


class ExitTapRepeatTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle

    def tap(self, name, now):
        o = Observation('arena_lobby', {'arena_action': 'arena_rivals', 'arena_xy': [860, 354]}, {})
        self.w.rec.observation = o; self.w.streak = 2
        return self.a.tap(o, name, [950, 514], now)

    def test_back_is_not_resent_even_if_callers_clock_jumps(self):
        self.assertTrue(self.tap('arena_back', 100.0))
        # The caller's 'now' is far later, but real time has not passed.
        self.assertFalse(self.tap('arena_back', 10_000.0))
        self.assertEqual(len(self.f.adb.taps), 1)

    def test_other_actions_keep_the_existing_cooldown_only(self):
        self.assertTrue(self.tap('arena_rivals', 100.0))
        self.assertTrue(self.tap('arena_rivals', 102.0))


if __name__ == '__main__':
    unittest.main()
