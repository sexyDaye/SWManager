"""2026-11-27 20:34 옥절 29th: after a right swipe the last pool page stopped at origin 39; 70/82 read 0 of 22 tiles,
the frame stayed unverified and the game auto-picked picks 4-5 (Leo, then no speed lead). The tile borders give the origin."""
import json
import unittest
from pathlib import Path
from PIL import Image
from swmanager.world_arena import Controller
from swmanager.world_arena_adapter import WorldScreenAdapter
from swmanager.world_arena_screen import normalized
from swmanager.world_arena_live import WorldVision
from swmanager.vision import Recognizer
from swmanager.skill_catalog import SkillPlanner

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'qa-native/pool-right-end-20261127'


class PoolEdgeOrigin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')
        profile = json.loads((ROOT / 'profiles/rta-local-account2.json').read_text(encoding='utf8'))
        controller = Controller('account2', profile['favorites'], planner=planner)
        vision = WorldVision(ROOT / 'profiles', Recognizer(ROOT / 'profiles/account2.json').energy_bank)
        cls.ad = WorldScreenAdapter('account2', controller, vision, profile, ROOT)

    def read(self, name):
        im = normalized(Image.open(FIX / name).convert('RGB'))
        self.ad.pool_origin = 70
        cells = self.ad.pool_grid(im)
        return self.ad.pool_origin, [self.ad.identity(im[y:y + 73, x:x + 73])[0] for x, y in cells]

    def test_right_end_page_reads_its_tiles(self):
        origin, ids = self.read('right-end-origin39.png')
        self.assertIn(origin, (38, 39, 40))
        known = [i for i in ids if i]
        self.assertGreaterEqual(len(known), 6)                 # pool_verified threshold
        self.assertEqual(len(known), len(set(known)))
        self.assertIn('15712', known)                          # 주노, the candidate the swipe looked for

    def test_first_page_keeps_its_origin(self):
        origin, ids = self.read('first-page-origin70.jpg')
        self.assertEqual(origin, 70)
        self.assertGreaterEqual(len([i for i in ids if i]), 6)

    def test_edge_measure(self):
        for name, want in (('right-end-origin39.png', 39), ('first-page-origin70.jpg', 71)):
            im = normalized(Image.open(FIX / name).convert('RGB'))
            self.assertLessEqual(abs(WorldScreenAdapter.edge_pool_origin(im) - want), 1, name)


if __name__ == '__main__':
    unittest.main()
