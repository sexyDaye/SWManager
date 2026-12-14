"""2026-12-14 19:34~19:37 칸다소바 Hard 78: a purple light pillar behind the boss covered the 'Stage' label (glyph
0.78 < 0.85) and every battle rule missed for 3 minutes, so the Trial paused (tower_unknown_screen) mid-battle.
Rule tower_battle_glow_20261214: the '자동 진행중.' glyph (>= .95) plus a weaker 'Stage' glyph (>= .72)."""
import unittest
from pathlib import Path

from PIL import Image

from swmanager.vision import Recognizer

ROOT = Path(__file__).resolve().parents[1]


class BattleGlow(unittest.TestCase):
    def test_glow_battle_is_a_tower_battle(self):
        r = Recognizer(ROOT / 'profiles/account3.json')
        im = Image.open(ROOT / 'tests/data/tower-hard78-20261214/battle-glow-78-kandasoba.png').convert('RGB')
        for size in (im.size, (1280, 720), (1000, 562)):
            self.assertEqual(r.tower.facts(im.resize(size, Image.Resampling.LANCZOS)).get('state'), 'tower_battle', size)


if __name__ == '__main__':
    unittest.main()
