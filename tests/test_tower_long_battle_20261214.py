"""2026-12-14 16:42 칸다소바 Hard 74: a 9-minute boss fight alternated battle frames with unknown ones (skill-name
banners). The unknown clock was not reset by battle frames and the account paused (tower_unknown_screen)."""
import unittest

from swmanager.vision import Observation
import test_safety as fixture


class LongBattle(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.t = self.w.tower_cycle
        self.t.task = {'enabled': True, 'target': 'hard', 'mode': 'hard', 'verified_mode': 'hard', 'phase': 'battle',
                       'inflight': True, 'batch_start': 74, 'batch_end': 80, 'current_floor': 74, 'cleared': {'hard': 73}}

    def frame(self, state, now):
        o = Observation(state, {}, {}); self.w.rec.observation = o; self.w.streak = 2
        self.t.reconcile(o, now); self.t.tick(o, now)

    def test_battle_frames_keep_a_long_fight_alive(self):
        now = 0.0
        while now < 600:                       # 10 minutes: unknown, battle, unknown ...
            self.frame('unknown', now); now += 4
            self.frame('tower_battle', now); now += 4
        self.assertFalse(self.w.paused.is_set(), self.w.paused_reason if hasattr(self.w, 'paused_reason') else '')
        self.assertEqual(self.f.adb.taps, [])

    def test_only_unknown_frames_still_pause(self):
        now = 0.0
        self.frame('tower_battle', now)
        while now < 200:
            now += 4; self.frame('unknown', now)
        self.assertTrue(self.w.paused.is_set())


if __name__ == '__main__':
    unittest.main()
