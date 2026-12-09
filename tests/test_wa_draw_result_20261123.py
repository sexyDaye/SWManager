"""2026-11-23 12:36 account3: a World Arena DRAW result was never recognized (result_pending);
the match stayed pending, later matches ran on top of it and every restart restored it."""
import json
import unittest
from pathlib import Path
from PIL import Image

from swmanager.vision import Recognizer
from swmanager.skill_catalog import SkillPlanner
from swmanager.world_arena import Controller
from swmanager.world_arena_adapter import WorldScreenAdapter
from swmanager.world_arena_live import WorldVision

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / 'tests/fixtures/wa-result-20261123'


class DrawResult(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rec = Recognizer(ROOT / 'profiles/account3.json')
        cls.planner = SkillPlanner.load(ROOT / 'data-reference/swarfarm/catalog.json')

    def adapter(self):
        profile = json.loads((ROOT / 'profiles/world-arena-account2.json').read_text(encoding='utf8'))
        c = Controller('account3', profile['favorites'], planner=self.planner)
        c.budget.reserve('ea637eb7b1eb4fe8be5b031f1cf47f49', 4)
        return WorldScreenAdapter('account3', c, WorldVision(ROOT / 'profiles', self.rec.energy_bank), profile, ROOT)

    def test_draw_is_a_settled_result(self):
        f = self.adapter().describe(Image.open(FIX / 'draw-account3.png').convert('RGB'), 1.0)
        self.assertEqual((f['stage'], f.get('result'), f['verified']), ('result', 'draw', True))
        self.assertIn('close_result', f['controls'])


if __name__ == '__main__':
    unittest.main()
