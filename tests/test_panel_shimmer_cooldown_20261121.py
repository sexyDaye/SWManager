"""2026-11-21 challenge audit (shared screen reader: ranked, challenge, SWC).

- Xing Zhe: the moving gold shimmer on the selected skill-1 icon dropped its match
  to .87 (< .88) on 41 of 171 turns -> basic attack missing -> turn_pending flicker
  (up to 6 s before acting). The gold-bordered slot of the proven actor is accepted.
- Maris: white artwork touching the cooldown '1' gave IoU .83 (< .88) -> cooled-down
  skill 3 read as ready -> two dropped taps, 4.4 s lost per turn.
"""
import json
import unittest
from pathlib import Path

import cv2
import numpy as np

from swmanager.world_arena_screen import SkillPanel

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'tests/fixtures/panel-20261121'
CATALOG = json.loads((ROOT / 'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))
ICONS = ROOT / 'data-reference/swarfarm/icons/skills'


def frame(name):
    return np.ascontiguousarray(cv2.imdecode(np.fromfile(str(FIX / (name + '.png')), np.uint8), 1)[..., ::-1])


class PanelShimmerCooldown(unittest.TestCase):
    def test_selected_shimmer_keeps_basic_attack_ready(self):
        panel = SkillPanel(CATALOG, ICONS, ['16813', '35013', '18611', '16111'])
        for name in ('xingzhe-selected-shimmer', 'xingzhe-selected-plain'):
            d = panel.describe(frame(name))
            self.assertTrue(d['verified'], name)
            self.assertEqual(d['actor_com2us_id'], '16813')
            self.assertIs(d['ready_skills'][1128], True, name)
            self.assertEqual(d['selected_skill'], 1, name)
            self.assertIs(d['ready_skills'][1138], False)       # passive stays unusable

    def test_cooldown_digit_touching_artwork_is_not_ready(self):
        panel = SkillPanel(CATALOG, ICONS, ['27213', '36711', '18611', '31311'])
        for name in ('maris-skill3-cooldown', 'maris-turn-start'):
            d = panel.describe(frame(name))
            self.assertEqual(d['actor_com2us_id'], '36711')
            self.assertIs(d['ready_skills'][5404], False, name)
            self.assertIs(d['ready_skills'][5399], False, name)
            self.assertIs(d['ready_skills'][5394], True, name)


if __name__ == '__main__':
    unittest.main()
