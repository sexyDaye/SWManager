"""2026-12-15 21:3x account1 paused on '시험의 탑 - 43층' (tower_preparation_unverified).

At full size the outlines of '4' and '3' touched and closed a small gold pocket between them; it was read
as a third glyph, the 1000-px read gave 43 and the two reads never agreed. Real frame: the Trial
preparation screen of account1 (adb screencap, no input).
"""
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from swmanager.framecache import normalized
from swmanager.tower import outlined_glyphs
from swmanager.vision import Recognizer

ROOT = Path(__file__).resolve().parents[1]
FRAME = ROOT / 'tests/fixtures/tower-floor-20261215/account1-43.png'


class TowerFloorPocketTests(unittest.TestCase):
    def test_floor_43_is_read_on_both_sizes(self):
        image = Image.open(FRAME).convert('RGB')
        facts = Recognizer(ROOT / 'profiles/account1.json').tower.facts(image, normalized=normalized(image))
        self.assertEqual(facts.get('state'), 'tower_preparation')
        self.assertEqual(facts.get('floor'), 43)
        self.assertEqual(facts.get('team_count'), 5)

    def test_short_pocket_between_digits_is_not_a_glyph(self):
        # two 30-px digits with a closed 8-px pocket between them, as the touching outlines made it
        a = np.zeros((40, 60), np.uint8)
        a[5:35, 5:20] = 255; a[5:35, 35:50] = 255; a[15:23, 24:30] = 255
        self.assertEqual(len(outlined_glyphs(Image.fromarray(a).convert('RGB'), 100)), 2)


if __name__ == '__main__':unittest.main()
