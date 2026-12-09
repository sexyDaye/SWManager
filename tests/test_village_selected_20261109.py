"""2026-11-09 19:38-21:05 account1 stayed paused on the village with a building
selected (bottom menu 크리스탈/정보/편집). The red-energy icon check scored .917
because the translucent bar showed a different village background.
"""
import unittest
from pathlib import Path
from PIL import Image
from swmanager.vision import Recognizer

ROOT = Path(__file__).resolve().parents[1]


class SelectedBuildingVillageTests(unittest.TestCase):
    def test_selected_building_village_is_home_with_a_deselect_point(self):
        for name in ('account1-2105.png', 'account1-now.png'):
            image = Image.open(ROOT / 'evidence/rune-full-20261109' / name).convert('RGB')
            o = Recognizer(ROOT / 'profiles/account1.json').recognize(image)
            self.assertEqual((o.state, o.facts.get('menu')), ('dungeon_home', 'facility'), name)
            self.assertTrue(o.facts.get('deselect_xy'), name)

    def test_home_red_energy_is_read_in_one_frame(self):
        # account1 had 102 red energy but brief arena peeks never finished the
        # async OCR, so dimension auto never started.
        cases = [('rune-full-20261109/account1-2105.png', 102, 35),
                 ('idle-facility-20261109/account1-home-idle.png', 78, 16),
                 ('rune-full-20261109/account1-2234.png', 108, 15)]  # timers cover the icons
        rec = Recognizer(ROOT / 'profiles/account1.json')
        for name, red, energy in cases:
            o = rec.recognize(Image.open(ROOT / 'evidence' / name).convert('RGB'))
            self.assertEqual((o.facts.get('red_energy'), o.facts.get('energy')), (red, energy), name)

    def test_other_screens_are_unchanged(self):
        rec = Recognizer(ROOT / 'profiles/account2.json')
        o = rec.recognize(Image.open(ROOT / 'evidence/rune-full-20261109/account2-rune-full.png').convert('RGB'))
        self.assertEqual((o.state,o.facts.get('rune_full')), ('finished','true'))
        o = rec.recognize(Image.open(ROOT / 'evidence/idle-facility-20261109/account1-home-idle.png').convert('RGB'))
        self.assertEqual(o.facts.get('menu'), 'basic')


if __name__ == '__main__':
    unittest.main()
