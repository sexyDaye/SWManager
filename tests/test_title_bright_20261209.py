"""2026-12-09 18:18 account3: 'Touch to Start' in its bright phase scored 0.94-0.96 (< 0.97), the relogin waited."""
import unittest
from pathlib import Path
from PIL import Image
from swmanager.startup import StartupVision

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'tests/data/account-switch-20261209'


class TitleBright(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = StartupVision(ROOT / 'profiles')

    def test_bright_phase_is_the_title(self):
        f = self.v.facts(Image.open(DATA / 'title-bright-1000.png').convert('RGB'))
        self.assertEqual((f.get('state'), f.get('startup_action'), f.get('startup_xy')),
                         ('startup_title', 'startup_start', [500, 480]))

    def test_village_is_not_the_title(self):
        self.assertNotEqual(self.v.facts(Image.open(DATA / 'village-1000.png').convert('RGB')).get('state'),
                            'startup_title')


if __name__ == '__main__':
    unittest.main()
