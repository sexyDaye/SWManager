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


class BossNewGear(unittest.TestCase):
    """19:54~19:57 Hard 80 boss: the game update (12-14) changed the battle settings icon (grey gear -> white gear on
    a dark square), so the boss rules (which need the old gear) all missed and the Trial paused. New-gear rules."""
    def test_boss_80_with_new_gear(self):
        r = Recognizer(ROOT / 'profiles/account3.json')
        im = Image.open(ROOT / 'tests/data/tower-hard80-20261214/battle-boss-80-kandasoba.png').convert('RGB')
        for size in (im.size, (1280, 720), (1000, 562)):
            f = r.tower.facts(im.resize(size, Image.Resampling.LANCZOS))
            self.assertEqual(f.get('state'), 'tower_battle', size)
            self.assertEqual(f.get('floor'), 80, size)


if __name__ == '__main__':
    unittest.main()
