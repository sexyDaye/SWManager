"""2026-12-16 12:12 옥절 시탑 II 충전: '60에 구입하시겠습니까?' 창이 열리는 도중 프레임을 일반 상점 판독이
III/300/90(뒤 카드)으로 읽어 즉시 'Unverified recharge product or price' 정지. 시탑 충전 중 확인 안 된 구매 창은
기다림(unknown). 설계 08."""
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'tests/fixtures/tower-charge-20261216'


class TowerChargeConfirmAnimation(unittest.TestCase):
    def test_opening_prompt_waits_and_settled_prompt_is_ii_on_three_profiles(self):
        opening = Image.open(FIX / 'account2-confirm60-opening.png').convert('RGB')
        settled = Image.open(FIX / 'account2-confirm60-settled.png').convert('RGB')
        for account in ('account1', 'account2', 'account3'):
            r = Recognizer(ROOT / 'profiles' / (account + '.json')); r.tower_charge.enabled = True
            o = r.recognize(opening)
            self.assertEqual(o.state, 'unknown', account)
            self.assertTrue(o.evidence.get('tower_charge_confirm_unverified'), account)
            o = r.recognize(settled)
            self.assertEqual((o.state, o.facts.get('product'), o.facts.get('price')), ('purchase_confirm', 'II', 60), account)


if __name__ == '__main__':
    unittest.main()
