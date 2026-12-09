"""2026-12-01 옥절 a1737301 09:47 / 희옥 959fd8d8 10:19: the last enemy (tall winged monster, top slot)
had its HP bar and arrow head under the combat timer; zero enemies were read and turns timed out."""
import json
import unittest
from pathlib import Path

from PIL import Image

from swmanager.world_arena_screen import ArrowTargets

ROOT = Path(__file__).resolve().parents[1]
FRAMES = ROOT / 'qa-native/wa-timer-hidden-enemy-20261201/frames'


class TimerHiddenTopEnemy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.targets = {}
        for account in ('account1', 'account2', 'account3'):
            p = json.loads((ROOT / f'profiles/world-arena-{account}.json').read_text(encoding='utf8'))
            cls.targets[account] = ArrowTargets(Image.open(ROOT / p['arrow_reference']).convert('RGB'), p['arrow_boxes'])

    def frame(self, name):
        return Image.open(FRAMES / name).convert('RGB')

    def test_hidden_top_enemy_becomes_one_target_on_its_body(self):
        for name, x in (('okjeol-a1737301-hidden-top.png', 307), ('heeok-959fd8d8-hidden-top.png', 477)):
            for account, t in self.targets.items():
                with self.subTest(frame=name, account=account):
                    units = t.describe(self.frame(name), 'enemy')
                    self.assertEqual(len(units), 1, units)
                    px, py = units[0]['point']
                    self.assertLessEqual(abs(px - x), 6)
                    self.assertTrue(125 <= py <= 145, units)     # monster body, below the timer
                    self.assertEqual(units[0]['id'], 'enemy:0')

    def test_ally_and_unsided_reads_unchanged(self):
        t = self.targets['account2']
        self.assertEqual([u for u in t.describe(self.frame('okjeol-a1737301-hidden-top.png'), 'ally') if u['side'] == 'enemy'], [])

    def test_sky_blob_and_visible_bar_frames_add_nothing(self):
        t = self.targets['account2']
        for name in ('neg-407d04e6-sky-blob.jpg', 'neg-ac508403-visible-bars.jpg'):
            with self.subTest(frame=name):
                units = t.describe(self.frame(name), 'enemy')
                self.assertFalse(any(u.get('arrow', [0, 99])[1] < 22 for u in units), units)


if __name__ == '__main__':
    unittest.main()
