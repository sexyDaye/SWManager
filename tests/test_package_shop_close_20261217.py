"""2026-12-17 08:33: the '12월의 따스한 한정 패키지' shop after login paused all three accounts.

Its close X sits on the character's crystal staff (generic X silhouette .818 < .85). With the fixed shop label and refund
footer verified, the X is accepted at .75 and only that X is tapped (never a price button; 옥절 shows crystal prices).
"""
import sys
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from swmanager.vision import Recognizer  # noqa: E402

FIX = Path(__file__).parent / 'fixtures' / 'package-shop-20261217'


class PackageShopClose(unittest.TestCase):
    def test_three_profiles_close_the_package_shop(self):
        for prof in ('account1', 'account2', 'account3'):
            rec = Recognizer(ROOT / 'profiles' / f'{prof}.json')
            for name in ('account2-crystal-price.png', 'account3-won-price.png'):
                with self.subTest(profile=prof, frame=name):
                    o = rec.recognize(Image.open(FIX / name).convert('RGB'))
                    self.assertEqual(o.state, 'dungeon_promotion')
                    self.assertEqual(o.facts.get('overlay'), 'package_shop')
                    x, y = o.facts['close_xy']
                    # The X itself (top-right slot), far from every price button (y >= 480).
                    self.assertTrue(960 <= x <= 990 and 55 <= y <= 80, (x, y))

    def test_village_is_not_a_package_shop(self):
        rec = Recognizer(ROOT / 'profiles' / 'account1.json')
        o = rec.recognize(Image.open(FIX / 'account1-village.png').convert('RGB'))
        self.assertNotEqual(o.facts.get('overlay'), 'package_shop')


if __name__ == '__main__':
    unittest.main()
