"""2026-11-21 21:39: the all-accounts Arena request was refused for account3 (paused by
dungeon_selection_required after a stop-battle dialog nobody of ours opened). Screen-
verification pauses are recoverable for an explicit request; sale pauses still refuse."""
import unittest
from swmanager.vision import Observation
import test_safety as fixture


class PausedArenaRequest(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle

    def request(self, reason):
        self.w.pause(reason); self.w.reason = reason
        home = Observation('dungeon_home', {'menu': 'basic', 'wings': 5}, {})
        self.a.start_request('c-' + reason, lambda *a: None, observation=home)

    def test_screen_pauses_resume_for_an_explicit_request(self):
        for reason in ('dungeon_selection_required', 'remote_command_timeout', 'exploration_screen_unverified'):
            self.a.request = None; self.a.phase = ''
            self.request(reason)
            self.assertIsNotNone(self.a.request, reason)
            self.assertFalse(self.w.paused.is_set(), reason)

    def test_sale_pause_still_refuses(self):
        with self.assertRaises(ValueError):
            self.request('추적 중인 판매의 추가 확인창이 아닙니다')


if __name__ == '__main__':
    unittest.main()
