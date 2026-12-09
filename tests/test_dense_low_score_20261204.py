"""2026-12-04 design 34 D1 fix 9 (all accounts): bright light-element / white opponent portraits on the washed ban
screen score .80-.84 in shape (SCORE .84) and stayed unknown (light unicorn 21514 in 옥절 09b9df6c and 희옥
8fb63175). Accept them below SCORE only when the top is alone in the variant band and leads every other family by
LOW_MARGIN. Element-variant ties (panda 8e3a33f0) stay unknown. Read-only: evidence frames + catalog icons."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools/claude'))

EV = ROOT / 'data-runtime/world-arena-evidence'
CASES = [  # (match, frame, layout, slot, expected)
    ('8fb63175a01d4ff3ba35f6ee5c60e35a', '0020', 'ALT', 4, '21514'),
    ('09b9df6ce89b43f7a3c94e456a3706ab', '0024', 'ALT', 1, '21514'),
    ('8e3a33f084a342fcbf81165a3dc57a6b', '0019', 'OPP', 0, None),   # panda element variants tie -> unknown
]


class LowScoreRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from rta_local.portrait import DenseCatalogPortraits
        cls.d = DenseCatalogPortraits(ROOT / 'data-reference/swarfarm')
        cls.idx = {v: i for i, v in enumerate(cls.d.ids)}

    def r(self, *rows):
        return [(v, .02, self.idx[i]) for v, i in rows]

    def test_lone_top_with_margin_is_accepted(self):
        self.assertTrue(self.d.low_score_ok(self.r((.82, '21514'), (.66, '18812'))))

    def test_variant_in_band_is_refused(self):
        self.assertFalse(self.d.low_score_ok(self.r((.82, '21514'), (.80, '21511'), (.60, '18812'))))

    def test_small_margin_is_refused(self):
        self.assertFalse(self.d.low_score_ok(self.r((.82, '21514'), (.75, '18812'))))

    def test_below_low_score_is_refused(self):
        self.assertFalse(self.d.low_score_ok(self.r((.79, '21514'), (.50, '18812'))))

    def test_failure_in_the_rule_keeps_unknown(self):
        with patch.object(type(self.d), 'low_score_ok', side_effect=RuntimeError('x')):
            jpg = EV / CASES[0][0] / (CASES[0][1] + '.jpg')
            if not jpg.exists():
                self.skipTest('evidence frame missing')
            import harvest_draft_portraits as H
            from swmanager.world_arena_adapter import OPP_ALTERNATE
            crop = np.ascontiguousarray(H.crops(jpg, OPP_ALTERNATE)[4])
            self.assertIsNone(self.d.identify(crop))


class RealBanFrames(unittest.TestCase):
    def test_white_portraits_and_variant_tie(self):
        import harvest_draft_portraits as H
        from rta_local.portrait import DenseCatalogPortraits
        from swmanager.world_arena_adapter import OPP, OPP_ALTERNATE
        d = DenseCatalogPortraits(ROOT / 'data-reference/swarfarm')
        for match, frame, layout, slot, expected in CASES:
            jpg = EV / match / (frame + '.jpg')
            if not jpg.exists():
                self.skipTest('evidence frame missing ' + match)
            crop = np.ascontiguousarray(H.crops(jpg, OPP if layout == 'OPP' else OPP_ALTERNATE)[slot])
            with self.subTest(match=match[:8]):
                self.assertEqual(d.identify(crop), expected)


if __name__ == '__main__':
    unittest.main()
