"""2026-12-09 19:23: 훈익's village (another camera/ground) gave facility_button None (portal scored 0.85-0.88),
so the automatic red-energy request (dimension:karzhan) waited in the village. Two 훈익 portal variants (design 40)."""
import unittest
from pathlib import Path
from PIL import Image
from swmanager.dungeons import Navigation

ROOT = Path(__file__).resolve().parents[1]


class HunikFacility(unittest.TestCase):
    def test_hunik_portal_is_found(self):
        nav = Navigation(ROOT / 'profiles')
        f = nav.facts(Image.open(ROOT / 'tests/data/account-switch-20261209/hunik-village-portal-1000.png').convert('RGB'))
        self.assertEqual((f.get('state'), f.get('menu')), ('dungeon_home', 'basic'))
        x, y = f['facility_button']
        self.assertTrue(370 <= x <= 410 and 350 <= y <= 395, f)


if __name__ == '__main__':
    unittest.main()
