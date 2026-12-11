"""2026-12-11 14:51 다에 (user: "점령전 저렇게 패배나 승리가 뜨면 눌러서 닫도록 로직넣어줄래요"): the siege end notice
'DEFEATED / 점령전에서 2위를 하였습니다' was not recognized (defeat text template made on another rank) and stayed 10 min
until a game restart. The real screenshot is kept locally in evidence/ (not committed)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHOT = ROOT / 'evidence/siege-defeat-20261211/defeated-rank2.png'
VICTORY = ROOT / 'qa-native/siege-end-20261117/siege-victory.png'


class SiegeDefeat(unittest.TestCase):
    def nav(self, account):
        from swmanager.vision import Recognizer
        return Recognizer(str(ROOT / ('profiles/%s.json' % account))).navigation

    @unittest.skipUnless(SHOT.exists(), 'local screenshot')
    def test_rank2_defeat_is_a_siege_end_page_on_every_account(self):
        from PIL import Image
        im = Image.open(SHOT).convert('RGB')
        for account in ('account1', 'account2', 'account3'):
            f = self.nav(account).facts(im, promotion_only=True)
            self.assertEqual((f.get('overlay'), f.get('overlay_page'), f.get('close_verified')),
                             ('siege_attack_result', 'siege_end_defeat', True), account)

    @unittest.skipUnless(VICTORY.exists(), 'local screenshot')
    def test_victory_unchanged(self):
        from PIL import Image
        f = self.nav('account1').facts(Image.open(VICTORY).convert('RGB'), promotion_only=True)
        self.assertEqual(f.get('overlay_page'), 'siege_end_victory')

    def test_plain_screen_is_not_a_siege_page(self):
        from PIL import Image
        im = Image.new('RGB', (1920, 1080), (60, 120, 40))
        self.assertIsNone(self.nav('account1').facts(im, promotion_only=True).get('overlay'))


if __name__ == '__main__':
    unittest.main()
