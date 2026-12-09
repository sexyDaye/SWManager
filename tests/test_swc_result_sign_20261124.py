"""2026-11-24 19:12 account2/account3: SWC VICTORY '1173(+8)' / '1114(+4+1)' with the plus read
by OCR as '춘'/'훼' -> unverified result, the close tap was never sent and both stopped after
180 s ('챌린지 미확인 화면: 입력 중단'). Real frames."""
import unittest
from pathlib import Path

from PIL import Image

from rta_challenge.runtime import MODES

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'tests/fixtures/swc-result-20261124'


class SwcResultSign(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vision = MODES['swc']['vision'](ROOT)

    def read(self, name):
        self.vision._result = None
        return self.vision.result(Image.open(FIX / name))

    def test_plus_read_as_hangul_is_a_victory_with_close_control(self):
        for name in ('account2-plus-as-hangul.jpg', 'account3-plus-as-hangul.jpg', 'account2-counting.jpg'):
            r = self.read(name)
            self.assertTrue(r['verified'], name)
            self.assertEqual(r['result'], 'victory', name)
            self.assertIn('close_result', r['controls'])


if __name__ == '__main__':
    unittest.main()
