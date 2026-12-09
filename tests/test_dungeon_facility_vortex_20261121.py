"""2026-11-21 11:09/11:36 account1: the village portal showed a swirl and floating rune
stones; the plain facility body matched only .896-.912, facility_button stayed None and
the initial dungeon entry waited 5 minutes -> remote_command_timeout (all accounts share it)."""
import unittest
from pathlib import Path
from PIL import Image

from swmanager.vision import Recognizer

FIX = Path(__file__).parent / 'fixtures' / 'village-20261121'


class VortexFacility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = Recognizer('profiles/account1.json')

    def test_swirl_portal_is_the_battle_facility(self):
        for name in ('account1-vortex-1143.png', 'account1-vortex-1152.png'):
            o = self.r.recognize(Image.open(FIX / name).convert('RGB'))
            self.assertEqual(o.state, 'dungeon_home', name)
            self.assertEqual(o.facts.get('menu'), 'basic', name)
            x, y = o.facts.get('facility_button') or (0, 0)
            self.assertTrue(540 <= x <= 600 and 430 <= y <= 475, (name, x, y))

    def test_swirl_village_is_recognized_within_the_input_window(self):
        # 2026-11-21 12:36: 2.3 s per frame > 2 s fresh-frame limit -> windows_frame_expired.
        import time
        im = Image.open(FIX / 'account1-vortex-1152.png').convert('RGB')
        self.r.recognize(im)
        best = min(self._timed(im) for _ in range(3))
        self.assertLess(best, 1.2)

    def _timed(self, im):
        import time
        t = time.perf_counter()
        o = self.r.recognize(im)
        self.assertTrue(o.facts.get('facility_button'))
        return time.perf_counter() - t

    def test_arena_home_basic_uses_exact_body_first(self):
        n = Image.open(FIX / 'account1-vortex-1143.png').convert('RGB').resize((1000, 562))
        x, y = self.r.arena.locate_exact_body(n)
        self.assertTrue(540 <= x <= 600 and 430 <= y <= 475)

    def test_battle_screen_has_no_facility(self):
        o = self.r.navigation.facts(Image.open(Path(__file__).parent / 'fixtures' / 'panel-20261121' / 'maris-turn-start.png').convert('RGB'))
        self.assertIsNone(o.get('facility_button'))


if __name__ == '__main__':
    unittest.main()
