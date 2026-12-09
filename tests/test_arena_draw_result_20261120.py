"""2026-11-20 11:17 account3: the Arena DRAW result alternated between
'arena_victory' and 'unknown' every frame ('아레나' subtitle over bright battle
effects scored .81-.85), so the reward tap (two stable frames) never went out."""
import unittest
from pathlib import Path
from PIL import Image

from swmanager.vision import Recognizer

ROOT = Path(__file__).resolve().parents[1]
FRAMES = ('draw-a-account3.png', 'draw-b-account3.png')


class DrawResult(unittest.TestCase):
    def test_both_live_frames_are_the_draw_result_all_accounts(self):
        for account in ('account1', 'account2', 'account3'):
            r = Recognizer(ROOT / f'profiles/{account}.json')
            for name in FRAMES:
                facts = r.arena.facts(Image.open(ROOT / 'evidence/arena-draw-20261120' / name).convert('RGB'))
                self.assertEqual((facts.get('state'), facts.get('arena_result'), facts.get('arena_action')),
                                 ('arena_victory', 'draw', 'arena_reward'), (account, name))


if __name__ == '__main__':
    unittest.main()
