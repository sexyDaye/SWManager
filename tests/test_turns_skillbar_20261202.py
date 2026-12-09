"""Design 34 §7.5 (2026-12-02): replay turns from the skill bar (tools/ml/turns.py)."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'ml'))
import turns as T  # noqa: E402


class SkillName(unittest.TestCase):
    def test_cut_name_matches_actor_skill(self):
        # 시즈카 (25011): '불타는 영혼' cut mid-animation
        self.assertEqual(T.ocr_skill(['불타는 영'], '25011'), ('1', False))

    def test_passive_is_flagged(self):
        # 미후왕 (16812) 3 = '금고아(패시브)'
        self.assertEqual(T.ocr_skill(['금고아(패시'], '16812'), ('3', True))

    def test_garbage_has_no_answer(self):
        self.assertIsNone(T.ocr_skill(['구ö卜(퍠'], '25011'))
        self.assertIsNone(T.ocr_skill([], '25011'))


class Glow(unittest.TestCase):
    def test_white_ring_scores_high(self):
        f = np.zeros((562, 1000, 3), np.uint8)
        f[95:145, 95:145] = 255          # white ring around a 38 px icon at (100,100)
        f[103:135, 103:135] = 40
        self.assertGreater(T.glow(f, (100, 100, 38)), .5)
        self.assertLess(T.glow(np.zeros((562, 1000, 3), np.uint8), (100, 100, 38)), .01)


if __name__ == '__main__':
    unittest.main()
