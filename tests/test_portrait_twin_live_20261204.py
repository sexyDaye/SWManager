"""2026-12-04: live identify() follows the pick-rate 'twin' rule only for identical icons (as popup_pick does).
DB self-scan (qa-native/twin-live-20261204/scan_twin.json): icon 30615 was answered 30614 via the twin rule on the
different-picture pair 30612/30614; identical twins (23115/23215 …) keep their World Arena answer."""
import unittest
from unittest.mock import patch

import numpy as np
from rta_local import portraits as P


class TwinRule(unittest.TestCase):
    def ranked(self, a, b):
        return [(0.9, a, a, 0.5), (0.9, b, b, 0.5)]

    def test_identical_twin_keeps_pick_rate_answer(self):
        with patch.object(P, 'scores', return_value=self.ranked('23215', '23115')), \
             patch.object(P, 'same_picture', return_value=True), \
             patch.object(P, '_picks', return_value={'23115': .3, '23215': .01}):
            self.assertEqual(P.identify(np.zeros((100, 100, 3), np.uint8)), '23115')

    def test_different_pictures_are_not_guessed(self):
        with patch.object(P, 'scores', return_value=self.ranked('32113', '32111')), \
             patch.object(P, 'same_picture', return_value=False), \
             patch.object(P, '_picks', return_value={'32113': .3, '32111': .01}):
            self.assertIsNone(P.identify(np.zeros((100, 100, 3), np.uint8)))

    def test_clear_and_hue_rules_unchanged(self):
        with patch.object(P, 'scores', return_value=[(0.95, '1', '1', .5), (0.80, '2', '2', .5)]):
            self.assertEqual(P.identify(np.zeros((100, 100, 3), np.uint8)), '1')
        with patch.object(P, 'scores', return_value=[(0.90, '1', '1', .40), (0.90, '2', '2', .90)]):
            self.assertEqual(P.identify(np.zeros((100, 100, 3), np.uint8)), '2')

    def test_real_icons(self):
        idx, imgs = P._raw_index()
        if '30615' not in idx or '23115' not in idx:
            self.skipTest('portrait DB not present')
        self.assertNotEqual(P.identify(imgs[idx['30615']].astype(np.uint8)), '30614')
        self.assertIn(P.identify(imgs[idx['23115']].astype(np.uint8)), {'23115', '23215'})


if __name__ == '__main__':
    unittest.main()
