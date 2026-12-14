"""2026-12-14 19:17 칸다소바 Hard 77: the READY label next to the right pillar scored 0.90~0.94 against the old
templates (threshold .94), so the map was read without ready_xy and the Trial waited on the map with no input.
A template cut from that frame is added (ready_label_hard77_20261214)."""
import unittest
from pathlib import Path

from PIL import Image

from swmanager.vision import Recognizer

ROOT = Path(__file__).resolve().parents[1]


class ReadyHard77(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = Recognizer(ROOT / 'profiles/account3.json')

    def test_ready_77_is_read_at_every_size(self):
        im = Image.open(ROOT / 'tests/data/tower-hard77-20261214/map-ready-77-kandasoba.png').convert('RGB')
        for size in (im.size, (1280, 720), (1000, 562)):
            f = self.r.tower.facts(im.resize(size, Image.Resampling.LANCZOS))
            self.assertEqual(f.get('state'), 'tower_map', size)
            self.assertEqual(f.get('mode'), 'hard', size)
            self.assertEqual(f.get('floor'), 77, size)
            x, y = f['ready_xy']
            self.assertTrue(700 <= x <= 745 and 230 <= y <= 260, (size, f['ready_xy']))


if __name__ == '__main__':
    unittest.main()
