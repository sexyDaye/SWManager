"""2026-11-21 19:52 account3: the completed-repeat icon closed the rival list, but on the
lobby the icon check waited for 2 stable frames while the rival tap (paired frame
confirmation) went on the first -> rivals open/close loop (31 times). Same gate now."""
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Observation
import test_safety as fixture

FIX = Path(__file__).parent / 'fixtures' / 'arena-badge-20261121'


class PairedBadge(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.a = self.w.arena_cycle
        self.w.cfg['arena_rivals_enabled'] = True
        self.w.cfg['paired_frame_confirmation'] = True; self.w.cfg['stable_frames'] = 2

    def test_lobby_presses_the_icon_on_the_first_paired_frame(self):
        w = self.w
        w.last_image = Image.open(FIX / 'account3-lobby-badge.png').convert('RGB')
        self.a.set_phase('drain'); self.a.request = {'id': 'r', 'callback': lambda *a: None, 'expires': 1e9}
        o = Observation('arena_lobby', {'arena_action': 'arena_rivals', 'arena_xy': [860, 354], 'wings': 5}, {})
        w.streak = 1; w.rec.observation = o
        self.assertTrue(self.a.tick(o, 100))
        self.assertEqual(w.last_action, 'arena_open_completed_dungeon')

    def test_without_pairing_two_frames_are_still_required(self):
        w = self.w; w.cfg['paired_frame_confirmation'] = False
        w.last_image = Image.open(FIX / 'account3-lobby-badge.png').convert('RGB')
        self.a.set_phase('drain')
        o = Observation('arena_lobby', {'arena_action': 'arena_rivals', 'arena_xy': [860, 354], 'wings': 5}, {})
        w.streak = 1; w.rec.observation = o
        self.assertFalse(self.a.open_completed_badge(o, 'arena_lobby', 100))


if __name__ == '__main__':
    unittest.main()
