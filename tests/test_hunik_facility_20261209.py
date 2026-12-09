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

    def test_fresh_tap_proof_uses_the_same_portal_templates(self):
        # 19:43: the arena-marker proof refused the tap 30+ times; the body proof accepts it.
        nav = Navigation(ROOT / 'profiles')
        im = Image.open(ROOT / 'tests/data/account-switch-20261209/hunik-village-portal-1000.png').convert('RGB')
        point = nav.locate_facility_body(im, [389, 372])
        self.assertIsNotNone(point)
        self.assertLessEqual(max(abs(point[0] - 389), abs(point[1] - 372)), 8)

    def test_no_portal_away_from_it(self):
        nav = Navigation(ROOT / 'profiles')
        im = Image.open(ROOT / 'tests/data/account-switch-20261209/hunik-village-portal-1000.png').convert('RGB')
        self.assertIsNone(nav.locate_facility_body(im, [800, 200]))


    def test_dae_portal_after_village_camera_moved(self):
        # 20:00 다에: the village camera had moved; the portal sat under the bottom menu
        # (repeat_facility_not_found). After a drag it shows with other ground (0.86-0.92).
        nav = Navigation(ROOT / 'profiles')
        f = nav.facts(Image.open(ROOT / 'tests/data/account-switch-20261209/dae-village-portal-1000.png').convert('RGB'))
        x, y = f['facility_button']
        self.assertTrue(615 <= x <= 650 and 285 <= y <= 325, f)

    def test_dae_hidden_portal_is_not_guessed(self):
        nav = Navigation(ROOT / 'profiles')
        f = nav.facts(Image.open(ROOT / 'tests/data/account-switch-20261209/dae-village-portal-hidden-1000.png').convert('RGB'))
        self.assertEqual(f.get('state'), 'dungeon_home')
        self.assertIsNone(f.get('facility_button'))


if __name__ == '__main__':
    unittest.main()
