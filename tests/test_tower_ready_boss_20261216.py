"""2026-12-16 11:57 옥절 Hard 60: the boss floor's READY sits under a red helmet icon, so the label's background
differs from every normal-floor READY template (best 0.86 < .94). The map was read without ready_xy and the Trial
waited on the map with no input (the user played it by hand). A template cut from the user's screenshot is added
(ready_label_boss60_20261216 and a 1-px-shifted cut ready_label_boss60b_20261216, since a screenshot cut is
sensitive to sub-pixel phase), and a map without READY for 90 s now pauses with tower_ready_unverified (with a
saved frame) instead of waiting silently. Design 08."""
import unittest
from pathlib import Path

from PIL import Image

from swmanager.vision import Recognizer, Observation

ROOT = Path(__file__).resolve().parents[1]


class BossReady(unittest.TestCase):
    def test_boss_ready_is_read_on_three_profiles_and_sizes(self):
        im = Image.open(ROOT / 'tests/data/tower-boss60-20261216/map-ready-60-okjeol-user.png').convert('RGB')
        for account in ('account1', 'account2', 'account3'):
            r = Recognizer(ROOT / 'profiles' / (account + '.json'))
            for size in ((1920, 1080), (1280, 720), (1000, 562)):
                f = r.tower.facts(im.resize(size, Image.Resampling.LANCZOS))
                self.assertEqual((f.get('state'), f.get('mode')), ('tower_map', 'hard'), (account, size))
                x, y = f['ready_xy']
                self.assertTrue(355 <= x <= 400 and 145 <= y <= 185, (account, size, f['ready_xy']))

    def test_normal_ready_77_still_wins_over_boss_template(self):
        r = Recognizer(ROOT / 'profiles/account3.json')
        im = Image.open(ROOT / 'tests/data/tower-hard77-20261214/map-ready-77-kandasoba.png').convert('RGB')
        f = r.tower.facts(im)
        self.assertEqual(f.get('floor'), 77)
        x, y = f['ready_xy']
        self.assertTrue(700 <= x <= 745 and 230 <= y <= 260, f['ready_xy'])


class MapWithoutReadyPauses(unittest.TestCase):
    def setUp(self):
        import test_safety as fixture
        self.f = fixture.SafetyTests(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        self.w = self.f.w; self.t = self.w.tower_cycle
        self.t.task = {'enabled': True, 'target': 'both', 'mode': 'hard', 'verified_mode': 'hard', 'phase': 'enter',
                       'inflight': False, 'current_floor': 60, 'cleared': {'hard': 59}}

    def observed(self, state, facts):
        o = Observation(state, facts, {}); self.w.rec.observation = o; self.w.streak = 2; return o

    def test_ninety_seconds_on_a_map_without_ready_pauses(self):
        self.t.tick(self.observed('tower_map', {'mode': 'hard'}), 100)
        self.t.tick(self.observed('tower_map', {'mode': 'hard'}), 180)
        self.assertFalse(self.w.paused.is_set())
        self.t.tick(self.observed('tower_map', {'mode': 'hard'}), 191)
        self.assertTrue(self.w.paused.is_set())
        self.assertEqual(self.w.reason, 'tower_ready_unverified')

    def test_leaving_the_map_restarts_the_clock(self):
        self.t.tick(self.observed('tower_map', {'mode': 'hard'}), 100)
        self.t.tick(self.observed('dungeon_map', {}), 150)
        self.t.tick(self.observed('tower_map', {'mode': 'hard'}), 200)
        self.t.tick(self.observed('tower_map', {'mode': 'hard'}), 280)
        self.assertFalse(self.w.paused.is_set())


if __name__ == '__main__':
    unittest.main()
