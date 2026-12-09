"""2026-11-09: opponent draft portraits were rarely identified (0 of 5 at the ban in 61%).

DenseCatalogPortraits matches every awakened catalog icon by face template and
splits elemental variants by colour. Reference ban screens were checked by eye.
"""
import json
import unittest
from pathlib import Path
from PIL import Image
from swmanager.world_arena_screen import normalized
from swmanager.world_arena_adapter import OPP, OPP_ALTERNATE
from rta_local.portrait import DenseCatalogPortraits

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'evidence/wa-opponent-20261109'
EXPECTED = {
    'c7f0a7f5': ['18611', '23711', '33312', '21811', '15713'],   # Woosa, Haegang, Paul Phoenix, Josephine, Seara
    '0b725218': ['35913', '28012', '13812', '31315', '21012'],  # Stark, Ashour, Vanessa, Velaska, Racuni
}


class DenseOpponentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dense = DenseCatalogPortraits(ROOT / 'data-reference/swarfarm')

    def crops(self, name, boxes):
        im = normalized(Image.open(FIX / f'ban-{name}.jpg'))
        return [im[y1:y2, x1:x2] for x1, y1, x2, y2 in boxes]

    def test_reference_ban_screens_identify_all_five(self):
        for name, expected in EXPECTED.items():
            with self.subTest(match=name):
                self.dense.slots.clear()
                self.assertEqual([self.dense.identify(c) for c in self.crops(name, OPP_ALTERNATE)], expected)

    def test_wrong_layout_crops_are_rejected_not_guessed(self):
        self.dense.slots.clear()
        found = [self.dense.identify(c) for c in self.crops('c7f0a7f5', OPP)]
        self.assertLessEqual(sum(i is not None for i in found), 1)

    def test_slot_cache_is_reverified_and_dropped_when_portrait_changes(self):
        self.dense.slots.clear()
        a, b = self.crops('c7f0a7f5', OPP_ALTERNATE)[:2]
        self.assertEqual(self.dense.identify(a, 'slot'), '18611')
        self.assertEqual(self.dense.identify(a, 'slot'), '18611')
        self.assertEqual(self.dense.identify(b, 'slot'), '23711')   # new monster in the same slot


class BanFallbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from swmanager.skill_catalog import SkillPlanner
        from rta_local.policy import DraftPolicy
        cls.draft = DraftPolicy(SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json'))

    def test_under_three_known_bans_slot_zero(self):
        slots = [f'opponent:{i}' for i in range(5)]
        self.assertEqual(self.draft.ban(slots, {'opponent:3': '16811', 'opponent:4': '23711'}), 'opponent:0')

    def test_three_known_uses_threat_choice_among_known(self):
        slots = [f'opponent:{i}' for i in range(5)]
        ids = {'opponent:1': '16811', 'opponent:2': '23711', 'opponent:3': '18611'}
        self.assertIn(self.draft.ban(slots, ids), set(ids))


if __name__ == '__main__':
    unittest.main()
