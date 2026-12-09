"""2026-11-22 14:59 account1: SWC VICTORY with a bonus ('1055(+15+1)', OCR '十' for '+')
had no verdict and the runner stayed on the result screen; a failed read was cached."""
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image

from rta_challenge.runtime import SwcVision

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'tests/fixtures/swc-result-20261122'


class BonusResult(unittest.TestCase):
    def test_bonus_victory_and_plain_defeat(self):
        v = SwcVision(ROOT)
        r = v.result(Image.open(FIX / 'victory-bonus-settled.png').convert('RGB'))
        self.assertEqual((r['verified'], r['result']), (True, 'victory'))
        r = SwcVision(ROOT).result(Image.open(ROOT / 'evidence/swc-20261120/result-defeat-account2.png').convert('RGB'))
        self.assertEqual((r['verified'], r['result']), (True, 'defeat'))

    def test_lookalike_signs_and_bonus_terms(self):
        im = Image.open(FIX / 'victory-bonus-settled.png').convert('RGB')
        for text, expect in (('1055(十15十1)', 'victory'), ('1040(一12)', 'defeat'), ('1040(—12+1)', 'defeat'), ('1050(0)', 'draw')):
            v = SwcVision(ROOT)
            line = {'text': text, 'words': [{'x': 300, 'width': 50}]}
            with patch('swmanager.daily_missions.ocr_lines', return_value=[line]):
                r = v.result(im)
            if expect == 'victory' or expect == 'draw':
                self.assertEqual(r.get('result'), expect, text)
            else:   # the frame shows VICTORY: the defeat word check must not contradict a defeat read
                self.assertIn(r.get('result'), ('defeat', None), text)

    def test_failed_read_is_not_cached(self):
        v = SwcVision(ROOT)
        im = Image.open(FIX / 'victory-bonus-settled.png').convert('RGB')
        with patch('swmanager.daily_missions.ocr_lines', return_value=[]):
            self.assertFalse(v.result(im)['verified'])
        self.assertEqual(v.result(im)['result'], 'victory')      # read again on the next frame


if __name__ == '__main__':
    unittest.main()
